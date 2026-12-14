"""Generate the synthetic evaluation data from the policy numbers.
  data/conversations_dev.jsonl   20 conversations: use these to TUNE (cache threshold etc.)
  data/conversations_test.jsonl  40 conversations: report results on these only
  data/lookalike_pairs.jsonl     cache safety test: pairs that look alike but must (or must not) share an answer
IMPORTANT: this data is synthetic. The cache saving depends on how often questions repeat (POOL controls that);
state the repeat rate whenever you quote a saving."""
import json, random, sys
sys.path.insert(0, ".")
from policypaisa import config, rules
from policypaisa.policy_data import POLICY

V = config.ACTIVE_VERSION
GRADES = ["A", "B", "C"]
METRO = ["Bengaluru", "Mumbai", "Delhi", "Chennai", "Pune"]
NONMETRO = ["Mysuru", "Nagpur", "Jaipur", "Kochi"]
Q = {
 "meals": ["What is the meal limit during business travel?", "How much can I claim for food while travelling?", "Is there a daily cap on meal expenses?"],
 "cab": ["Can I claim a cab from the airport?", "What is the taxi reimbursement limit?", "How much can I claim for an Uber to the client office?"],
 "hotel": ["What is the hotel limit per night?", "How much hotel cost can I claim?", "Is there a cap on hotel stays?"],
 "mobile": ["How much mobile bill is reimbursed?", "Can I claim my internet bill? What is the limit?", "What is the monthly phone reimbursement limit?"],
}
PROC = {
 "deadline": (["How many days do I have to submit a claim?", "What is the deadline for submitting expenses?", "Within how many days should I file a reimbursement claim?"], {"numbers": [30], "clause": "§7.1"}),
 "payout": (["When will I get the money after approval?", "How soon will finance pay me?"], {"numbers": [10], "clause": "§7.4"}),
 "approval": (["Who approves my claim?", "Does my claim need department head approval?"], {"numbers": [10000], "clause": "§7.3"}),
 "receipt": (["Do I need a receipt for small expenses?", "When is an invoice required?"], {"numbers": [200], "clause": "§7.2"}),
 "not_reimbursable": (["Can I claim alcohol with dinner?", "Are traffic fines reimbursable?", "Can I claim my spouse's flight?"],
                      {"any": ["not reimbursable", "cannot", "can't", "not allowed", "isn't", "not eligible", "not covered", "not reimbursed"], "clause": "§8.1"}),
}
AIR_Q = ["Which class can I fly?", "Can I book a business class flight?", "How early should I book flight tickets?"]
GRADE_MSG = ["Grade {g}", "I am in Grade {g}", "My grade is {g}"]
AMT_MSG = ["I spent ₹{a}.", "The bill was ₹{a}, how much is eligible?", "I paid ₹{a} for it."]
KW = {"grade": "grade", "city_type": "metro"}

def limit_of(topic, g, c):
    p = POLICY[V]
    return {"meals": lambda: p["meals_per_day"][g], "cab": lambda: p["cab_per_trip"][c][g],
            "hotel": lambda: p["hotel_per_night"][c][g], "mobile": lambda: p["mobile_per_month"][g]}[topic]()

def expect_answer(topic, g, c, amount):
    lim = limit_of(topic, g, c)
    nums = [lim]
    if amount is not None:
        nums += [min(amount, lim)] + ([amount - lim] if amount > lim else [])
    return {"kind": "answer", "numbers": sorted(set(nums)), "clause": rules.clause_for(topic, {"city_type": c})}

def make_pool(rng):
    pool = []
    for topic in Q:
        for g in GRADES:
            for c in (["metro", "non-metro"] if topic in ("cab", "hotel") else [None]):
                lim = limit_of(topic, g, c)
                amount = round(lim * rng.choice([0.6, 0.9, 1.15, 1.4]) / 10) * 10
                pool.append((topic, g, c, amount))
    rng.shuffle(pool)
    return pool

def city_word(c, rng): return rng.choice(METRO if c == "metro" else NONMETRO)

def build(n, seed, split):
    rng = random.Random(seed); pool = make_pool(rng)
    weights = [1 / (i + 1) ** 0.8 for i in range(len(pool))]     # repeat rate: a few scenarios are asked often
    convs = []
    for i in range(n):
        shape = rng.choices(["S1", "S2", "S3", "S4", "P", "AIR"], [.30, .15, .10, .15, .20, .10])[0]
        turns = []
        if shape == "P":
            t = rng.choice(list(PROC)); qs, exp = PROC[t]
            turns.append({"user": rng.choice(qs), "expect": {"kind": "answer", **exp}})
        elif shape == "AIR":
            g = rng.choice(GRADES)
            turns.append({"user": rng.choice(AIR_Q), "expect": {"kind": "ask", "ask": ["grade"]}})
            turns.append({"user": rng.choice(GRADE_MSG).format(g=g), "expect": {"kind": "answer", "numbers": [7], "clause": "§6.1"}})
        else:
            topic, g, c, amount = rng.choices(pool, weights)[0]
            needs_city = topic in ("cab", "hotel")
            q = rng.choice(Q[topic]); city = city_word(c, rng) if needs_city else None
            if shape == "S3":
                msg = f"{q.rstrip('?')} for Grade {g}" + (f" in {city}" if needs_city else "") + f"? I spent ₹{amount:,}."
                turns.append({"user": msg, "expect": expect_answer(topic, g, c, amount)})
            elif shape == "S2":
                missing = ["grade"] + (["city_type"] if needs_city else [])
                turns.append({"user": q, "expect": {"kind": "ask", "ask": missing}})
                msg = f"Grade {g}" + (f", {city}" if needs_city else "") + f". I spent ₹{amount:,}."
                turns.append({"user": msg, "expect": expect_answer(topic, g, c, amount)})
            else:   # S1 and S4
                give_city_first = needs_city and rng.random() < .5
                u1 = q if not give_city_first else f"{q.rstrip('?')} in {city}?"
                missing = ["grade"] + (["city_type"] if needs_city and not give_city_first else [])
                turns.append({"user": u1, "expect": {"kind": "ask", "ask": missing}})
                msg = rng.choice(GRADE_MSG).format(g=g)
                if needs_city and not give_city_first: msg = f"Grade {g}, {city}"
                turns.append({"user": msg, "expect": expect_answer(topic, g, c, None)})
                turns.append({"user": rng.choice(AMT_MSG).format(a=f"{amount:,}"), "expect": expect_answer(topic, g, c, amount)})
                if shape == "S4":
                    t2 = rng.choice([t for t in Q if t != topic])
                    known_city = c if needs_city else None
                    if t2 in ("cab", "hotel") and known_city is None:
                        turns.append({"user": f"And what about {t2}?", "expect": {"kind": "ask", "ask": ["city_type"]}})
                        c2 = rng.choice(["metro", "non-metro"])
                        turns.append({"user": f"It is {city_word(c2, rng)}", "expect": expect_answer(t2, g, c2, None)})
                    else:
                        c2 = known_city if t2 in ("cab", "hotel") else None
                        turns.append({"user": f"And what about {t2}?", "expect": expect_answer(t2, g, c2, None)})
        convs.append({"id": f"{split}-{i:02d}", "shape": shape, "turns": turns})
    return convs

def lookalikes():
    pairs = []
    def msg(topic, g, city, amt):
        return f"What is the {topic} limit for Grade {g}" + (f" in {city}" if city else "") + (f"? I spent ₹{amt:,}." if amt else "?")
    for topic, g, city, amt in [("meal", "A", None, None), ("cab", "B", "Bengaluru", 1100), ("hotel", "C", "Mysuru", 3200), ("mobile", "B", None, 1200)]:
        base = msg(topic, g, city, amt)
        other_city = {"Bengaluru": "Mumbai", "Mysuru": "Nagpur"}.get(city)
        pairs.append({"a": base, "b": msg(topic, g, other_city, amt) if other_city else f"Grade {g}: how much can I claim for {topic}?" + (f" I spent ₹{amt:,}." if amt else ""),
                      "reuse": True, "why": "same facts, different wording"})
        pairs.append({"a": base, "b": msg(topic, {"A": "B", "B": "C", "C": "B"}[g], city, amt), "reuse": False, "why": "grade differs"})
        if city:
            pairs.append({"a": base, "b": msg(topic, g, {"Bengaluru": "Mysuru", "Mysuru": "Bengaluru"}[city], amt), "reuse": False, "why": "city type differs"})
        if amt:
            pairs.append({"a": base, "b": msg(topic, g, city, amt + 400), "reuse": False, "why": "amount differs"})
    pairs.append({"a": msg("meal", "A", None, None), "b": msg("hotel", "A", "Mumbai", None), "reuse": False, "why": "topic differs"})
    pairs.append({"a": msg("meal", "A", None, None), "b": msg("meal", "A", None, None), "reuse": False, "versions": ["v1", "v2"], "why": "policy version differs"})
    pairs.append({"a": msg("meal", "A", None, None), "b": msg("meal", "A", None, None), "reuse": True, "versions": ["v2", "v2"], "why": "identical question, same version"})
    return pairs

def write(path, rows):
    (config.DATA / path).write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")

if __name__ == "__main__":
    dev, test = build(20, 11, "dev"), build(40, 23, "test")
    write("conversations_dev.jsonl", dev); write("conversations_test.jsonl", test); write("lookalike_pairs.jsonl", lookalikes())
    for name, c in [("dev", dev), ("test", test)]:
        print(name, len(c), "conversations,", sum(len(x["turns"]) for x in c), "turns")
    print("lookalike pairs:", len(lookalikes()))
