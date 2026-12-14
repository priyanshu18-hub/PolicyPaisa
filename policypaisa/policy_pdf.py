"""Extract structured reimbursement policies and clauses from uploaded company PDFs."""
import io
import json
import re
from pypdf import PdfReader

from . import config, llm
from .policy_data import POLICY

_GRADE_RE = {
    "A": re.compile(r"grade\s*a\s*[:\-–=]?\s*(?:rs\.?|inr|₹)?\s*([\d,]+)", re.I),
    "B": re.compile(r"grade\s*b\s*[:\-–=]?\s*(?:rs\.?|inr|₹)?\s*([\d,]+)", re.I),
    "C": re.compile(r"grade\s*c\s*[:\-–=]?\s*(?:rs\.?|inr|₹)?\s*([\d,]+)", re.I),
}


def extract_pdf_text(pdf_bytes: bytes) -> tuple[str, int]:
    """Read text from PDF bytes using pypdf. Returns (text, page_count)."""
    reader = PdfReader(io.BytesIO(pdf_bytes))
    pages = []
    for page in reader.pages:
        txt = page.extract_text() or ""
        if txt.strip():
            pages.append(txt.strip())
    full = "\n\n".join(pages).strip()
    if not full:
        raise ValueError("No selectable text found in PDF. Please upload a text-based PDF (not a scanned image).")
    return full, len(reader.pages)


def _to_int(val):
    if val is None:
        return None
    if isinstance(val, (int, float)):
        return max(0, int(round(val)))
    m = re.search(r"[\d,]+", str(val))
    return max(0, int(m.group(0).replace(",", ""))) if m else None


def _extract_grades(chunk: str) -> dict:
    found = {}
    for g, pat in _GRADE_RE.items():
        m = pat.search(chunk)
        if m:
            found[g] = int(m.group(1).replace(",", ""))
    if not found:
        # Try slash/pipe or table-row pattern like "Meals ... 1200 / 900 / 600" or "1200  900  600"
        nums = [int(x.replace(",", "")) for x in re.findall(r"(?:rs\.?|inr|₹)\s*([\d,]+)", chunk, re.I)]
        if len(nums) >= 3:
            found = {"A": nums[0], "B": nums[1], "C": nums[2]}
    return found


def _regex_extract_policy(text: str) -> dict:
    """Deterministic fallback parser for company reimbursement PDFs."""
    patch = {}
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    # Company name detection
    for ln in lines[:8]:
        m = re.match(r"^(?:company|organization|organisation)\s*[:\-–]\s*(.+)$", ln, re.I)
        if m:
            patch["company_name"] = m.group(1).strip()[:80]
            break

    # Split into section blocks by headings or blank lines; if a block has multiple topics, fall back to line chunks
    raw_blocks = re.split(r"\n\s*\n|(?=^(?:§|\d+\.|##|\*\*))", text, flags=re.M)
    blocks = []
    for rb in raw_blocks:
        rb_lines = [ln.strip() for ln in rb.splitlines() if ln.strip()]
        topics_in_blk = sum(
            any(k in rb.lower() for k in ks)
            for ks in (
                ("meal", "food", "breakfast", "lunch", "dinner"),
                ("cab", "taxi", "local travel", "uber", "ola"),
                ("hotel", "lodging", "accommodation", "stay"),
                ("mobile", "internet", "broadband", "telecom", "phone"),
            )
        )
        if topics_in_blk > 1 and len(rb_lines) > 1:
            # Group lines by topic transitions so each line/subsection keeps its own grades
            cur = []
            for ln in rb_lines:
                if cur and any(k in ln.lower() for k in ("meal", "food", "cab", "taxi", "hotel", "lodging", "accommodation", "mobile", "internet", "broadband", "phone", "department head", "dept head", "receipt", "submit", "payout", "air")):
                    blocks.append("\n".join(cur))
                    cur = [ln]
                else:
                    cur.append(ln)
            if cur:
                blocks.append("\n".join(cur))
        else:
            blocks.append(rb)
    for blk in blocks:
        low = blk.lower()
        if any(k in low for k in ("meal", "food", "breakfast", "lunch", "dinner")):
            g = _extract_grades(blk)
            if g:
                patch.setdefault("meals_per_day", {}).update(g)
        if any(k in low for k in ("cab", "taxi", "local travel", "uber", "ola")):
            g = _extract_grades(blk)
            if "non-metro" in low or "non metro" in low or "tier-2" in low or "tier 2" in low:
                # Check if metro also appears in the same block
                if re.search(r"\bmetro\b", low) and "non-metro" in low:
                    parts = re.split(r"non[\s\-]*metro", blk, flags=re.I)
                    gm = _extract_grades(parts[0])
                    gn = _extract_grades(parts[1]) if len(parts) > 1 else {}
                    if gm:
                        patch.setdefault("cab_per_trip", {}).setdefault("metro", {}).update(gm)
                    if gn:
                        patch.setdefault("cab_per_trip", {}).setdefault("non-metro", {}).update(gn)
                elif g:
                    patch.setdefault("cab_per_trip", {}).setdefault("non-metro", {}).update(g)
            elif g:
                patch.setdefault("cab_per_trip", {}).setdefault("metro", {}).update(g)
        if any(k in low for k in ("hotel", "lodging", "accommodation", "stay")):
            g = _extract_grades(blk)
            if "non-metro" in low or "non metro" in low or "tier-2" in low or "tier 2" in low:
                if re.search(r"\bmetro\b", low) and "non-metro" in low:
                    parts = re.split(r"non[\s\-]*metro", blk, flags=re.I)
                    gm = _extract_grades(parts[0])
                    gn = _extract_grades(parts[1]) if len(parts) > 1 else {}
                    if gm:
                        patch.setdefault("hotel_per_night", {}).setdefault("metro", {}).update(gm)
                    if gn:
                        patch.setdefault("hotel_per_night", {}).setdefault("non-metro", {}).update(gn)
                elif g:
                    patch.setdefault("hotel_per_night", {}).setdefault("non-metro", {}).update(g)
            elif g:
                patch.setdefault("hotel_per_night", {}).setdefault("metro", {}).update(g)
        if any(k in low for k in ("mobile", "internet", "broadband", "telecom", "phone")):
            g = _extract_grades(blk)
            if g:
                patch.setdefault("mobile_per_month", {}).update(g)

    # Scalar thresholds across full text
    scalar_patterns = [
        ("dept_head_above", r"(?:dept\.?|department)\s*head.*?(?:above|exceeding|over|>)\s*(?:rs\.?|inr|₹)?\s*([\d,]+)"),
        ("receipt_above", r"(?:receipt|invoice).*?(?:above|exceeding|over|>)\s*(?:rs\.?|inr|₹)?\s*([\d,]+)"),
        ("submit_within_days", r"(?:submit|claim).*?within\s*(\d+)\s*days"),
        ("payout_working_days", r"(?:payout|paid|reimburs\w*).*?within\s*(\d+)\s*working\s*days"),
        ("air_advance_days", r"(?:air|flight|ticket).*?(?:at least|minimum)?\s*(\d+)\s*days\s*(?:in\s*advance|prior|before)"),
    ]
    for key, pat in scalar_patterns:
        m = re.search(pat, text, re.I | re.S)
        if m:
            patch[key] = int(m.group(1).replace(",", ""))

    # Extract concise custom clauses from PDF blocks so extra company policies are searchable in RAG
    custom = []
    for idx, blk in enumerate(blocks, 1):
        clean = " ".join(blk.split())
        if len(clean) < 35:
            continue
        first_line = blk.splitlines()[0].strip()[:60]
        title = re.sub(r"^[§#\d.\-\s]+", "", first_line).strip() or f"Company Clause {idx}"
        custom.append([f"§C.{len(custom) + 1}", title[:60], clean[:600]])
        if len(custom) >= 12:
            break
    if custom:
        patch["custom_clauses"] = custom
    return patch


def _llm_extract_policy(text: str) -> dict | None:
    if config.LLM_PROVIDER == "mock":
        return None
    system = (
        "You extract corporate reimbursement policy rules from text into STRICT JSON. "
        "Return ONLY a valid JSON object (no markdown fences) with any of these keys that appear in the text: "
        "company_name (string), effective (YYYY-MM-DD), "
        "meals_per_day ({A,B,C} ints in INR), "
        "cab_per_trip ({metro:{A,B,C}, non-metro:{A,B,C}} ints), "
        "hotel_per_night ({metro:{A,B,C}, non-metro:{A,B,C}} ints), "
        "mobile_per_month ({A,B,C} ints), "
        "dept_head_above (int), receipt_above (int), submit_within_days (int), "
        "payout_working_days (int), air_advance_days (int), "
        "custom_clauses (list of [section_id, title, summary] for any extra company reimbursement rules). "
        "Omit keys not mentioned in the document; never invent numbers."
    )
    user = f"Extract all reimbursement policy limits and rules from this company policy PDF:\n\n{text[:14000]}"
    try:
        res = llm.call("small", system, user, purpose="pdf_policy_extract", max_tokens=900)
        raw = res.text.strip()
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.I | re.S).strip()
        m = re.search(r"\{.*\}", raw, re.S)
        if not m:
            return None
        parsed = json.loads(m.group(0))
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def _sanitize_patch(raw: dict) -> dict:
    out = {}
    if raw.get("company_name"):
        out["company_name"] = str(raw["company_name"]).strip()[:80]
    if raw.get("effective"):
        out["effective"] = str(raw["effective"]).strip()[:20]
    for k in ("meals_per_day", "mobile_per_month"):
        if isinstance(raw.get(k), dict):
            sub = {}
            for g in ("A", "B", "C"):
                v = _to_int(raw[k].get(g))
                if v is not None:
                    sub[g] = v
            if sub:
                out[k] = sub
    for k in ("cab_per_trip", "hotel_per_night"):
        if isinstance(raw.get(k), dict):
            sub = {}
            for city in ("metro", "non-metro"):
                if isinstance(raw[k].get(city), dict):
                    csub = {}
                    for g in ("A", "B", "C"):
                        v = _to_int(raw[k][city].get(g))
                        if v is not None:
                            csub[g] = v
                    if csub:
                        sub[city] = csub
            if sub:
                out[k] = sub
    for k in ("dept_head_above", "receipt_above", "submit_within_days", "payout_working_days", "air_advance_days"):
        v = _to_int(raw.get(k))
        if v is not None:
            out[k] = v
    if isinstance(raw.get("custom_clauses"), list):
        cleaned = []
        for idx, item in enumerate(raw["custom_clauses"][:15], 1):
            if isinstance(item, (list, tuple)) and len(item) >= 3:
                cleaned.append([str(item[0])[:16], str(item[1])[:80], str(item[2])[:700]])
            elif isinstance(item, dict) and item.get("text"):
                cleaned.append([str(item.get("id") or f"§C.{idx}")[:16], str(item.get("title") or "Company Policy")[:80], str(item["text"])[:700]])
        if cleaned:
            out["custom_clauses"] = cleaned
    return out


def parse_policy_pdf(pdf_bytes: bytes, filename: str = "policy.pdf") -> dict:
    """Extract text from PDF and parse into a structured policy patch + metadata."""
    text, pages = extract_pdf_text(pdf_bytes)
    regex_patch = _sanitize_patch(_regex_extract_policy(text))
    llm_raw = _llm_extract_policy(text)
    method = "regex"
    merged = dict(regex_patch)
    if llm_raw:
        llm_patch = _sanitize_patch(llm_raw)
        if llm_patch:
            method = f"llm ({config.SMALL_MODEL}) + regex"
            for k, v in llm_patch.items():
                if isinstance(v, dict) and isinstance(merged.get(k), dict):
                    for sk, sv in v.items():
                        if isinstance(sv, dict) and isinstance(merged[k].get(sk), dict):
                            merged[k][sk].update(sv)
                        else:
                            merged[k][sk] = sv
                else:
                    merged[k] = v
    merged["source_pdf"] = filename[:120]
    return {
        "filename": filename,
        "pages": pages,
        "extracted_chars": len(text),
        "method": method,
        "patch": merged,
        "preview": text[:1200],
    }
