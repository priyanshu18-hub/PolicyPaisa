"""Invented reimbursement policy for the prototype (the brief asks teams to write their own).
The structured numbers below are the single source: the Markdown policy files and the rule engine
are both generated from / checked against them, so text and rules cannot drift apart."""

GRADES = ["A", "B", "C"]
CITY_TYPES = ["metro", "non-metro"]
METRO_CITIES = ["bengaluru", "bangalore", "mumbai", "delhi", "new delhi", "chennai", "kolkata", "hyderabad", "pune"]

POLICY = {
    "v1": {
        "effective": "2026-01-01",
        "meals_per_day": {"A": 800, "B": 600, "C": 400},
        "cab_per_trip": {"metro": {"A": 1200, "B": 900, "C": 600}, "non-metro": {"A": 800, "B": 600, "C": 400}},
        "hotel_per_night": {"metro": {"A": 6000, "B": 4000, "C": 2500}, "non-metro": {"A": 4500, "B": 3000, "C": 2000}},
        "mobile_per_month": {"A": 1500, "B": 1000, "C": 600},
        "submit_within_days": 30, "receipt_above": 200, "payout_working_days": 10, "dept_head_above": 10000,
        "air_advance_days": 7,
    },
    "v2": {
        "effective": "2026-10-01",
        "meals_per_day": {"A": 900, "B": 700, "C": 500},
        "cab_per_trip": {"metro": {"A": 1200, "B": 900, "C": 600}, "non-metro": {"A": 800, "B": 600, "C": 400}},
        "hotel_per_night": {"metro": {"A": 6000, "B": 4000, "C": 2500}, "non-metro": {"A": 4500, "B": 3000, "C": 2000}},
        "mobile_per_month": {"A": 1500, "B": 1000, "C": 600},
        "submit_within_days": 30, "receipt_above": 200, "payout_working_days": 10, "dept_head_above": 10000,
        "air_advance_days": 7,
    },
}

def clauses(version: str):
    """The policy as numbered clauses (these are the chunks that get indexed)."""
    p = POLICY[version]
    m, c, h, mo = p["meals_per_day"], p["cab_per_trip"], p["hotel_per_night"], p["mobile_per_month"]
    company = f" for {p['company_name']}" if p.get("company_name") else ""
    out = [
        ("§1.1", "Scope", f"This policy ({version}, effective {p['effective']}){company} covers reimbursement of business expenses for employees in Grades A, B and C. Expenses must be work-related and incurred during approved travel or work."),
        ("§2.1", "Meals", f"Daily meal limit during business travel: Grade A ₹{m['A']}, Grade B ₹{m['B']}, Grade C ₹{m['C']} per day. Alcohol is not included."),
        ("§3.1", "Cab and local travel", f"Cab or taxi limit per trip in metro cities (Bengaluru, Mumbai, Delhi, Chennai, Kolkata, Hyderabad, Pune): Grade A ₹{c['metro']['A']}, Grade B ₹{c['metro']['B']}, Grade C ₹{c['metro']['C']}. A receipt is required for every cab claim."),
        ("§3.2", "Cab in non-metro cities", f"Cab or taxi limit per trip in non-metro cities: Grade A ₹{c['non-metro']['A']}, Grade B ₹{c['non-metro']['B']}, Grade C ₹{c['non-metro']['C']}. A receipt is required for every cab claim."),
        ("§4.1", "Hotel in metro cities", f"Hotel limit per night in metro cities: Grade A ₹{h['metro']['A']}, Grade B ₹{h['metro']['B']}, Grade C ₹{h['metro']['C']}. The hotel invoice is mandatory."),
        ("§4.2", "Hotel in non-metro cities", f"Hotel limit per night in non-metro cities: Grade A ₹{h['non-metro']['A']}, Grade B ₹{h['non-metro']['B']}, Grade C ₹{h['non-metro']['C']}. The hotel invoice is mandatory."),
        ("§5.1", "Mobile and internet", f"Monthly mobile and internet reimbursement: Grade A ₹{mo['A']}, Grade B ₹{mo['B']}, Grade C ₹{mo['C']} per month. The bill must be attached."),
        ("§6.1", "Air travel", f"Air tickets must be booked at least {p['air_advance_days']} days in advance. Grades B and C fly economy class. Grade A may fly business class only for flights longer than 6 hours; otherwise economy."),
        ("§7.1", "Submission deadline", f"Submit a claim within {p['submit_within_days']} days of the expense date. Claims submitted later are not reimbursed unless the department head approves an exception."),
        ("§7.2", "Receipts", f"A receipt or invoice is required for any single expense above ₹{p['receipt_above']}. Cab claims always need a receipt."),
        ("§7.3", "Approval", f"Your manager approves each claim first. Claims above ₹{p['dept_head_above']} also need department head approval."),
        ("§7.4", "Payout", f"After approval, finance pays the reimbursement within {p['payout_working_days']} working days."),
        ("§8.1", "Not reimbursable", "These are not reimbursable: alcohol, traffic fines and penalties, personal entertainment, and travel costs of family members."),
    ]
    for item in p.get("custom_clauses") or []:
        if isinstance(item, (list, tuple)) and len(item) >= 3:
            out.append((str(item[0]), str(item[1]), str(item[2])))
    return out

def render_markdown(version: str) -> str:
    lines = [f"# Reimbursement Policy {version}", ""]
    for cid, title, text in clauses(version):
        lines += [f"## {cid} {title}", text, ""]
    return "\n".join(lines)
