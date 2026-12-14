"""Deterministic rule engine: looks up limits and does the arithmetic so the LLM never has to."""
from .policy_data import POLICY

# topic -> (facts needed, clause id(s) for citation)
TOPICS = {
    "meals":   (["grade"], lambda f: "§2.1"),
    "cab":     (["grade", "city_type"], lambda f: "§3.1" if f.get("city_type") == "metro" else "§3.2"),
    "hotel":   (["grade", "city_type"], lambda f: "§4.1" if f.get("city_type") == "metro" else "§4.2"),
    "mobile":  (["grade"], lambda f: "§5.1"),
    "air":     (["grade"], lambda f: "§6.1"),
    "deadline": ([], lambda f: "§7.1"),
    "receipt": ([], lambda f: "§7.2"),
    "approval": ([], lambda f: "§7.3"),
    "payout":  ([], lambda f: "§7.4"),
    "not_reimbursable": ([], lambda f: "§8.1"),
}
# Retrieval hints: words that appear in the matching clause, so short follow-ups ("Grade C") still retrieve the right clause.
QUERY_HINT = {
    "meals": "meals daily limit food", "cab": "cab taxi limit per trip receipt", "hotel": "hotel limit per night invoice",
    "mobile": "mobile internet monthly limit bill", "air": "air travel flight tickets class advance booking economy business",
    "deadline": "submission deadline submit claim days", "receipt": "receipts invoice required above", "approval": "approval manager department head",
    "payout": "payout finance pays working days", "not_reimbursable": "not reimbursable alcohol fines entertainment family members",
}
PER = {"meals": "per day", "cab": "per trip", "hotel": "per night", "mobile": "per month"}

def required_facts(topic):
    return TOPICS[topic][0] if topic in TOPICS else []

def missing_facts(topic, facts):
    return [k for k in required_facts(topic) if not facts.get(k)]

def clause_for(topic, facts):
    return TOPICS[topic][1](facts) if topic in TOPICS else None

def solve(topic, facts, amount, version):
    """Return a dict of verified facts for the reply, or None if the topic needs facts we do not have."""
    if topic not in TOPICS or missing_facts(topic, facts):
        return None
    p = POLICY[version]
    out = {"topic": topic, "clause": clause_for(topic, facts), "version": version, "facts": dict(facts)}
    g, city = facts.get("grade"), facts.get("city_type")
    if topic == "meals":   out["limit"] = p["meals_per_day"][g]
    elif topic == "cab":   out["limit"] = p["cab_per_trip"][city][g]
    elif topic == "hotel": out["limit"] = p["hotel_per_night"][city][g]
    elif topic == "mobile": out["limit"] = p["mobile_per_month"][g]
    elif topic == "air":
        out["advance_days"] = p["air_advance_days"]
        out["class"] = "economy or business (business only if the flight is over 6 hours)" if g == "A" else "economy"
    elif topic == "deadline": out["days"] = p["submit_within_days"]
    elif topic == "receipt":  out["receipt_above"] = p["receipt_above"]
    elif topic == "approval": out["dept_head_above"] = p["dept_head_above"]
    elif topic == "payout":   out["working_days"] = p["payout_working_days"]
    elif topic == "not_reimbursable": out["items"] = "alcohol, traffic fines, personal entertainment, family members' travel"
    if "limit" in out:
        out["per"] = PER[topic]
        if amount is not None:
            out["amount"] = amount
            out["eligible"] = min(amount, out["limit"])
            out["excess"] = max(0, amount - out["limit"])
    return out

def solve_multi(claims, facts, version):
    """Solve multiple (topic, amount_or_None) items and compute combined totals."""
    items = []
    for topic, amt in claims:
        r = solve(topic, facts, amt, version)
        if r is not None:
            items.append(r)
    if not items:
        return None
    claimed = sum(x["amount"] for x in items if "amount" in x)
    eligible = sum(x["eligible"] for x in items if "eligible" in x)
    excess = sum(x["excess"] for x in items if "excess" in x)
    has_amounts = any("amount" in x for x in items)
    return {
        "topic": "multi",
        "version": version,
        "facts": dict(facts),
        "clause": items[0]["clause"],
        "clauses": [x["clause"] for x in items],
        "items": items,
        "totals": {"claimed": claimed, "eligible": eligible, "excess": excess} if has_amounts else None,
    }


def compose_multi(multi):
    """Plain-language summary for a multi-item reimbursement check."""
    lines = []
    for x in multi["items"]:
        t, c = x["topic"], x["clause"]
        if "limit" in x:
            s = f"- {t.title()} ({c}): limit ₹{x['limit']:,} {x['per']}"
            if "amount" in x:
                s += f" — claimed ₹{x['amount']:,}, eligible ₹{x['eligible']:,}"
                if x["excess"] > 0:
                    s += f", above limit ₹{x['excess']:,}"
            lines.append(s)
        else:
            lines.append(f"- {t.title()} ({c}): {compose(x)}")
    tot = multi.get("totals")
    if tot:
        lines.append(
            f"Total: ₹{tot['eligible']:,} eligible out of ₹{tot['claimed']:,} claimed"
            + (f" (₹{tot['excess']:,} above policy limits)." if tot["excess"] else " (all within limits).")
        )
    clauses_str = ", ".join(dict.fromkeys(multi.get("clauses", [])))
    lines.append(f"(Source: Policy {multi['version']} {clauses_str})")
    return "\n".join(lines)


def compose(r):
    """Plain-language reply from verified facts (used by the mock LLM and as the verification fallback)."""
    if "items" in r:
        return compose_multi(r)
    c = r["clause"]; t = r["topic"]
    if "limit" in r:
        base = f"The {t} limit for your grade is ₹{r['limit']:,} {r['per']}."
        if "amount" in r:
            if r["excess"] == 0:
                base += f" Your ₹{r['amount']:,} is within the limit, so ₹{r['eligible']:,} is eligible."
            else:
                base += f" Of your ₹{r['amount']:,}, ₹{r['eligible']:,} is eligible and ₹{r['excess']:,} is above the limit."
        return f"{base} Keep the receipt. (Source: Policy {r['version']} {c})"
    if t == "air":
        return f"Book at least {r['advance_days']} days in advance. You may fly {r['class']}. (Source: Policy {r['version']} {c})"
    if t == "deadline": return f"Submit within {r['days']} days of the expense date. (Source: Policy {r['version']} {c})"
    if t == "receipt":  return f"A receipt is required for any single expense above ₹{r['receipt_above']}; cab claims always need one. (Source: Policy {r['version']} {c})"
    if t == "approval": return f"Your manager approves first; claims above ₹{r['dept_head_above']:,} also need department head approval. (Source: Policy {r['version']} {c})"
    if t == "payout":   return f"Finance pays within {r['working_days']} working days after approval. (Source: Policy {r['version']} {c})"
    if t == "not_reimbursable": return f"Not reimbursable: {r['items']}. (Source: Policy {r['version']} {c})"
    return "Please contact HR."
