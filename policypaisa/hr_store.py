"""Local HR Portal store: approval queue, mistake-reversal & policy PRs, audit log, receipts, and email outbox."""
import copy, json, mimetypes, re, threading, time, uuid
from pathlib import Path
from . import config, notifier
from .policy_data import POLICY

_LOCK = threading.RLock()
_PATH = config.DATA / "hr_state.json"

ALLOWED_RECEIPT_EXTS = {".pdf", ".png", ".jpg", ".jpeg", ".webp"}
MAX_RECEIPT_BYTES = 10 * 1024 * 1024
MAX_RECEIPTS_PER_CLAIM = 10

_SEED_CLAIMS = [
    {
        "id": "CLM-1001",
        "employee": "Aarav Mehta",
        "employee_email": "aarav.mehta@company.example",
        "grade": "A",
        "city_type": "metro",
        "version": "v2",
        "summary": "Hotel (2 nights) ₹11,800 + Cab ₹1,050",
        "claimed": 12850,
        "eligible": 12850,
        "excess": 0,
        "needs_dept_head": True,
        "status": "pending",
        "note": "Client pitch trip to Mumbai; exceeds ₹10,000 dept-head threshold (§7.3).",
        "hr_note": "",
        "created_at": "2026-12-10 18:30",
        "history": [{"ts": "2026-12-10 18:30", "actor": "Aarav Mehta", "action": "submitted", "from": None, "to": "pending", "note": ""}],
    },
    {
        "id": "CLM-1002",
        "employee": "Priya Nair",
        "employee_email": "priya.nair@company.example",
        "grade": "B",
        "city_type": "metro",
        "version": "v2",
        "summary": "Meals ₹800, Cab ₹1,100, Hotel ₹4,500",
        "claimed": 6400,
        "eligible": 5600,
        "excess": 800,
        "needs_dept_head": False,
        "status": "needs_receipt",
        "note": "Cab receipt missing; requested upload per §3.1 / §7.2.",
        "hr_note": "Please attach the Uber PDF invoice for ₹1,100.",
        "created_at": "2026-12-10 16:15",
        "history": [
            {"ts": "2026-12-10 16:15", "actor": "Priya Nair", "action": "submitted", "from": None, "to": "pending", "note": ""},
            {"ts": "2026-12-10 16:40", "actor": "HR", "action": "decision", "from": "pending", "to": "needs_receipt", "note": "Attach Uber PDF invoice"},
        ],
    },
    {
        "id": "CLM-1003",
        "employee": "Rohan Kapoor",
        "employee_email": "rohan.kapoor@company.example",
        "grade": "C",
        "city_type": "non-metro",
        "version": "v2",
        "summary": "Mobile ₹550 + Meals ₹480",
        "claimed": 1030,
        "eligible": 1030,
        "excess": 0,
        "needs_dept_head": False,
        "status": "approved",
        "note": "Mysuru client visit expenses.",
        "hr_note": "Approved for payout within 10 working days (§7.4).",
        "created_at": "2026-12-09 14:10",
        "history": [
            {"ts": "2026-12-09 14:10", "actor": "Rohan Kapoor", "action": "submitted", "from": None, "to": "pending", "note": ""},
            {"ts": "2026-12-09 15:00", "actor": "HR", "action": "decision", "from": "pending", "to": "approved", "note": "Approved for payout"},
        ],
    },
]


def _read():
    with _LOCK:
        if _PATH.exists():
            try:
                data = json.loads(_PATH.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    data.setdefault("claims", [])
                    data.setdefault("prs", [])
                    data.setdefault("outbox", [])
                    data.setdefault("policy_v3", None)
                    return data
            except (OSError, ValueError):
                pass
        data = {"claims": copy.deepcopy(_SEED_CLAIMS), "prs": [], "outbox": [], "policy_v3": None}
        _write(data)
        return data


def _write(data):
    with _LOCK:
        _PATH.parent.mkdir(parents=True, exist_ok=True)
        _PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _push_outbox(data, entry):
    data.setdefault("outbox", []).insert(0, entry)
    data["outbox"] = data["outbox"][:50]


def _policy_notify_recipients(data):
    seen = set()
    out = []
    for r in config.HR_NOTIFY_EMAILS.split(","):
        r = r.strip()
        if r and "@" in r and r.lower() not in seen:
            seen.add(r.lower()); out.append(r)
    for c in data.get("claims", []):
        r = (c.get("employee_email") or "").strip()
        if r and "@" in r and r.lower() not in seen:
            seen.add(r.lower()); out.append(r)
    return out


def sync_policy_from_disk():
    """Restore published v3 policy into POLICY if present on disk."""
    with _LOCK:
        data = _read()
        v3 = data.get("policy_v3")
        if isinstance(v3, dict):
            POLICY["v3"] = v3
            config.ACTIVE_VERSION = "v3"


def list_claims():
    with _LOCK:
        return list(_read().get("claims", []))


def list_prs():
    with _LOCK:
        return list(_read().get("prs", []))


def list_outbox():
    with _LOCK:
        return list(_read().get("outbox", []))


def _receipts_dir() -> Path:
    return _PATH.parent / "receipts"


def _sanitize_receipt_filename(name: str) -> str:
    base = Path((name or "receipt.pdf").replace("\\", "/")).name.strip()
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(base).stem).strip("._") or "receipt"
    ext = Path(base).suffix.lower()
    return f"{stem[:80]}{ext[:12]}"


def _save_receipts_for_claim(claim_id: str, files, existing_count: int = 0):
    items = list(files or [])
    if not items:
        return []
    if existing_count + len(items) > MAX_RECEIPTS_PER_CLAIM:
        raise ValueError(f"At most {MAX_RECEIPTS_PER_CLAIM} receipts can be attached per claim.")
    dest_dir = _receipts_dir() / claim_id
    now = time.strftime("%Y-%m-%d %H:%M")
    saved = []
    written_paths = []
    try:
        for item in items:
            raw_name = item.get("filename") or "receipt"
            safe_name = _sanitize_receipt_filename(raw_name)
            ext = Path(safe_name).suffix.lower()
            if ext not in ALLOWED_RECEIPT_EXTS:
                allowed = ", ".join(sorted(ALLOWED_RECEIPT_EXTS))
                raise ValueError(f"Unsupported receipt file '{safe_name}'. Allowed types: {allowed}.")
            content = item.get("content")
            if not isinstance(content, (bytes, bytearray)) or len(content) == 0:
                raise ValueError(f"Receipt file '{safe_name}' is empty.")
            if len(content) > MAX_RECEIPT_BYTES:
                raise ValueError(f"Receipt file '{safe_name}' exceeds 10 MB limit.")
            rid = "RCP-" + uuid.uuid4().hex[:6].upper()
            stored_name = f"{rid}_{safe_name}"
            dest_dir.mkdir(parents=True, exist_ok=True)
            out_path = dest_dir / stored_name
            out_path.write_bytes(bytes(content))
            written_paths.append(out_path)
            ctype = (item.get("content_type") or "").strip()
            if not ctype:
                ctype = mimetypes.guess_type(safe_name)[0] or "application/octet-stream"
            cat = str(item.get("category") or "general").strip().lower()[:32] or "general"
            saved.append({
                "id": rid,
                "filename": safe_name,
                "stored_name": stored_name,
                "category": cat,
                "content_type": ctype,
                "size": len(content),
                "uploaded_at": now,
            })
    except Exception:
        for p in written_paths:
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass
        raise
    return saved


def submit_claim_with_mail(employee, grade, city_type, summary, claimed, eligible, excess=0, note="", version=None, employee_email="", receipts=None):
    """Submit a claim, send HR + employee emails, and return (claim, hr_mail, employee_mail)."""
    with _LOCK:
        data = _read()
        ver = version if version in POLICY else config.ACTIVE_VERSION
        pol = POLICY[ver]
        cid = "CLM-" + uuid.uuid4().hex[:4].upper()
        now = time.strftime("%Y-%m-%d %H:%M")
        saved_receipts = _save_receipts_for_claim(cid, receipts)
        hist_note = f"{len(saved_receipts)} receipt(s) attached" if saved_receipts else ""
        rec = {
            "id": cid,
            "employee": (employee or "Employee").strip()[:80],
            "employee_email": (employee_email or "").strip()[:120],
            "grade": grade.upper() if grade and grade.upper() in ("A", "B", "C") else "B",
            "city_type": "non-metro" if city_type == "non-metro" else "metro",
            "version": ver,
            "summary": (summary or "Reimbursement claim").strip()[:240],
            "claimed": max(0, int(claimed)),
            "eligible": max(0, int(eligible)),
            "excess": max(0, int(excess)),
            "needs_dept_head": int(claimed) > pol["dept_head_above"],
            "status": "pending",
            "note": (note or "").strip()[:400],
            "hr_note": "",
            "receipts": saved_receipts,
            "created_at": now,
            "history": [{"ts": now, "actor": (employee or "Employee").strip()[:80], "action": "submitted", "from": None, "to": "pending", "note": hist_note}],
        }
        data["claims"].insert(0, rec)
        mail_rec = notifier.notify_claim_submitted(rec)
        _push_outbox(data, mail_rec)
        emp_mail_rec = notifier.notify_claim_received_employee(rec)
        _push_outbox(data, emp_mail_rec)
        _write(data)
        return rec, mail_rec, emp_mail_rec


def submit_claim(employee, grade, city_type, summary, claimed, eligible, excess=0, note="", version=None, employee_email="", receipts=None):
    rec, _, _ = submit_claim_with_mail(
        employee, grade, city_type, summary, claimed, eligible, excess=excess,
        note=note, version=version, employee_email=employee_email, receipts=receipts,
    )
    return rec


def add_claim_receipts(claim_id, files, actor="Employee", reopen_if_needed=True):
    """Attach one or more receipt files to an existing claim."""
    with _LOCK:
        data = _read()
        claim = next((c for c in data["claims"] if c["id"] == claim_id), None)
        if not claim:
            return None, []
        existing = claim.setdefault("receipts", [])
        added = _save_receipts_for_claim(claim_id, files, existing_count=len(existing))
        if not added:
            return claim, []
        existing.extend(added)
        now = time.strftime("%Y-%m-%d %H:%M")
        prev_status = claim.get("status", "pending")
        next_status = "pending" if (reopen_if_needed and prev_status == "needs_receipt") else prev_status
        claim["status"] = next_status
        names = ", ".join(r["filename"] for r in added)
        claim.setdefault("history", []).append({
            "ts": now,
            "actor": (actor or "Employee").strip()[:80],
            "action": "receipt_uploaded",
            "from": prev_status,
            "to": next_status,
            "note": f"Uploaded {len(added)} receipt(s): {names}"[:200],
        })
        _write(data)
        return claim, added


def get_claim_receipt(claim_id, receipt_id):
    """Return (receipt_meta, resolved_path) for a stored receipt, or (None, None)."""
    with _LOCK:
        data = _read()
        claim = next((c for c in data["claims"] if c["id"] == claim_id), None)
        if not claim:
            return None, None
        meta = next((r for r in (claim.get("receipts") or []) if r.get("id") == receipt_id), None)
        if not meta or not meta.get("stored_name"):
            return None, None
        root = _receipts_dir().resolve()
        path = (root / claim_id / meta["stored_name"]).resolve()
        if root not in path.parents or not path.is_file():
            return None, None
        return copy.deepcopy(meta), path


def _apply_claim_status(data, claim, status, hr_note, actor="HR", action="decision"):
    prev = claim.get("status", "pending")
    now = time.strftime("%Y-%m-%d %H:%M")
    claim["status"] = status
    if hr_note is not None:
        claim["hr_note"] = hr_note.strip()[:400]
    claim["reviewed_at"] = now
    claim.setdefault("history", []).append({
        "ts": now, "actor": actor, "action": action, "from": prev, "to": status, "note": (hr_note or "").strip()[:200],
    })
    mail_rec = notifier.notify_claim_decision(claim, extra_note=hr_note or "")
    _push_outbox(data, mail_rec)
    return mail_rec


def decide_claim(claim_id, status, hr_note="", actor="HR"):
    if status not in ("pending", "approved", "rejected", "needs_receipt"):
        raise ValueError("Invalid status")
    with _LOCK:
        data = _read()
        for c in data["claims"]:
            if c["id"] == claim_id:
                mail_rec = _apply_claim_status(data, c, status, hr_note, actor=actor, action="decision")
                _write(data)
                return c, mail_rec
    return None, None


def policy_draft():
    with _LOCK:
        data = _read()
        if isinstance(data.get("policy_v3"), dict):
            return copy.deepcopy(data["policy_v3"])
        d = copy.deepcopy(POLICY["v2"])
        d["effective"] = time.strftime("%Y-%m-%d")
        return d


def _merge_policy_patch(base, patch):
    merged = copy.deepcopy(base)
    for key in ("meals_per_day", "mobile_per_month"):
        if isinstance(patch.get(key), dict):
            for g in ("A", "B", "C"):
                if g in patch[key]:
                    merged[key][g] = max(0, int(patch[key][g]))
    for key in ("cab_per_trip", "hotel_per_night"):
        if isinstance(patch.get(key), dict):
            for city in ("metro", "non-metro"):
                if isinstance(patch[key].get(city), dict):
                    for g in ("A", "B", "C"):
                        if g in patch[key][city]:
                            merged[key][city][g] = max(0, int(patch[key][city][g]))
    for key in ("submit_within_days", "receipt_above", "payout_working_days", "dept_head_above", "air_advance_days"):
        if key in patch and patch[key] is not None:
            merged[key] = max(0, int(patch[key]))
    if patch.get("effective"):
        merged["effective"] = str(patch["effective"])[:20]
    if "company_name" in patch:
        merged["company_name"] = str(patch["company_name"] or "").strip()[:80]
    if "source_pdf" in patch:
        merged["source_pdf"] = str(patch["source_pdf"] or "").strip()[:120]
    if "custom_clauses" in patch and isinstance(patch["custom_clauses"], list):
        merged["custom_clauses"] = [
            [str(c[0])[:16], str(c[1])[:80], str(c[2])[:700]]
            for c in patch["custom_clauses"][:15]
            if isinstance(c, (list, tuple)) and len(c) >= 3
        ]
    return merged


def _diff_policy(old_p, new_p):
    diffs = []
    if (old_p.get("company_name") or "") != (new_p.get("company_name") or "") and new_p.get("company_name"):
        diffs.append(f"Company: {new_p['company_name']}")
    for k, lbl in (("meals_per_day", "Meals/day"), ("mobile_per_month", "Mobile/mo")):
        for g in ("A", "B", "C"):
            if old_p[k][g] != new_p[k][g]:
                diffs.append(f"{lbl} Grade {g}: ₹{old_p[k][g]:,} → ₹{new_p[k][g]:,}")
    for k, lbl in (("cab_per_trip", "Cab/trip"), ("hotel_per_night", "Hotel/night")):
        for city in ("metro", "non-metro"):
            for g in ("A", "B", "C"):
                if old_p[k][city][g] != new_p[k][city][g]:
                    diffs.append(f"{lbl} ({city}) Grade {g}: ₹{old_p[k][city][g]:,} → ₹{new_p[k][city][g]:,}")
    for k, lbl, unit in (
        ("dept_head_above", "Dept head approval above", "₹"),
        ("receipt_above", "Receipt required above", "₹"),
        ("submit_within_days", "Claim deadline", "days"),
        ("payout_working_days", "Payout time", "working days"),
        ("air_advance_days", "Air advance booking", "days"),
    ):
        if old_p[k] != new_p[k]:
            val_fmt = (lambda v: f"₹{v:,}") if unit == "₹" else (lambda v: f"{v} {unit}")
            diffs.append(f"{lbl}: {val_fmt(old_p[k])} → {val_fmt(new_p[k])}")
    if len(new_p.get("custom_clauses") or []) != len(old_p.get("custom_clauses") or []):
        diffs.append(f"Company PDF clauses: {len(new_p.get('custom_clauses') or [])} section(s)")
    return diffs


def publish_policy_v3(patch, notify=True):
    """Merge edited limits onto draft/v2, activate Policy v3, and optionally notify subscribers."""
    with _LOCK:
        data = _read()
        current = POLICY.get("v3") or POLICY["v2"]
        new_v3 = _merge_policy_patch(policy_draft(), patch or {})
        diffs = _diff_policy(current, new_v3)
        POLICY["v3"] = new_v3
        config.ACTIVE_VERSION = "v3"
        data["policy_v3"] = new_v3
        mail_rec = None
        if notify:
            mail_rec = notifier.notify_policy_change("Policy v3 published", diffs, _policy_notify_recipients(data))
            _push_outbox(data, mail_rec)
        _write(data)
        return copy.deepcopy(new_v3), mail_rec, diffs


def reset_policy_v3(notify=True):
    with _LOCK:
        data = _read()
        POLICY.pop("v3", None)
        config.ACTIVE_VERSION = "v2"
        data["policy_v3"] = None
        mail_rec = None
        if notify:
            mail_rec = notifier.notify_policy_change("Reverted to Policy v2", ["Active reimbursement policy reverted to v2."], _policy_notify_recipients(data))
            _push_outbox(data, mail_rec)
        _write(data)
        return True, mail_rec


def create_claim_pr(claim_id, to_status, reason, requested_by="Employee"):
    """Open a Pull Request to reverse/correct a mistaken claim approval or rejection."""
    if to_status not in ("pending", "approved", "rejected", "needs_receipt"):
        raise ValueError("Invalid target status")
    with _LOCK:
        data = _read()
        claim = next((c for c in data["claims"] if c["id"] == claim_id), None)
        if not claim:
            return None
        pr_id = "PR-" + uuid.uuid4().hex[:4].upper()
        pr = {
            "id": pr_id,
            "kind": "claim_reversal",
            "title": f"Reverse {claim_id} ({claim['employee']}): {claim['status']} → {to_status}",
            "claim_id": claim_id,
            "employee": claim["employee"],
            "from_status": claim["status"],
            "to_status": to_status,
            "reason": (reason or "Mistake approval/rejection correction").strip()[:400],
            "requested_by": (requested_by or "Employee").strip()[:80],
            "status": "open",
            "created_at": time.strftime("%Y-%m-%d %H:%M"),
            "diffs": [f"Claim {claim_id} status: {claim['status']} → {to_status}"],
        }
        data.setdefault("prs", []).insert(0, pr)
        _write(data)
        return pr


def create_policy_pr(patch, reason, requested_by="HR"):
    """Open a Pull Request for a proposed Policy v3 change before merging live."""
    with _LOCK:
        data = _read()
        current = POLICY.get("v3") or POLICY["v2"]
        proposed = _merge_policy_patch(policy_draft(), patch or {})
        diffs = _diff_policy(current, proposed)
        if not diffs:
            diffs = ["No numeric changes vs current active policy"]
        pr_id = "PR-" + uuid.uuid4().hex[:4].upper()
        pr = {
            "id": pr_id,
            "kind": "policy_change",
            "title": f"Policy v3 proposal ({len(diffs)} change{'s' if len(diffs) != 1 else ''})",
            "patch": patch or {},
            "diffs": diffs,
            "reason": (reason or "Proposed reimbursement policy update").strip()[:400],
            "requested_by": (requested_by or "HR").strip()[:80],
            "status": "open",
            "created_at": time.strftime("%Y-%m-%d %H:%M"),
        }
        data.setdefault("prs", []).insert(0, pr)
        _write(data)
        return pr


def merge_pr(pr_id, reviewer="HR", note=""):
    with _LOCK:
        data = _read()
        pr = next((p for p in data.get("prs", []) if p["id"] == pr_id), None)
        if not pr or pr["status"] != "open":
            return None, None
        now = time.strftime("%Y-%m-%d %H:%M")
        pr["status"] = "merged"
        pr["reviewed_by"] = reviewer
        pr["reviewed_at"] = now
        pr["review_note"] = (note or "").strip()[:300]
        mail_rec = None
        if pr["kind"] == "claim_reversal":
            claim = next((c for c in data["claims"] if c["id"] == pr["claim_id"]), None)
            if claim:
                msg = f"Mistake reversal merged ({pr_id}): {pr['reason']}" + (f" · {note}" if note else "")
                mail_rec = _apply_claim_status(data, claim, pr["to_status"], msg, actor=reviewer, action=f"pr_merge({pr_id})")
        elif pr["kind"] == "policy_change":
            new_v3 = _merge_policy_patch(policy_draft(), pr.get("patch") or {})
            POLICY["v3"] = new_v3
            config.ACTIVE_VERSION = "v3"
            data["policy_v3"] = new_v3
            mail_rec = notifier.notify_policy_change(f"Policy v3 merged ({pr_id})", pr.get("diffs", []), _policy_notify_recipients(data))
            _push_outbox(data, mail_rec)
        _write(data)
        return pr, mail_rec


def close_pr(pr_id, reviewer="HR", note=""):
    with _LOCK:
        data = _read()
        pr = next((p for p in data.get("prs", []) if p["id"] == pr_id), None)
        if not pr or pr["status"] != "open":
            return None
        pr["status"] = "closed"
        pr["reviewed_by"] = reviewer
        pr["reviewed_at"] = time.strftime("%Y-%m-%d %H:%M")
        pr["review_note"] = (note or "").strip()[:300]
        _write(data)
        return pr


def undo_mistake_claim(claim_id, reason="Mistake approval/rejection reversed", actor="HR"):
    """One-click mistake reversal: creates and immediately merges a reversal PR back to pending."""
    pr = create_claim_pr(claim_id, "pending", reason, requested_by=actor)
    if not pr:
        return None, None, None
    merged, mail_rec = merge_pr(pr["id"], reviewer=actor, note="Instant mistake undo")
    claim = next((c for c in list_claims() if c["id"] == claim_id), None)
    return claim, merged, mail_rec
