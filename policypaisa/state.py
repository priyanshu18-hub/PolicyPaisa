"""Rule-based conversation state: topic, grade, city type and amount. No LLM calls, so it costs nothing."""
import re
from dataclasses import dataclass, field
from .policy_data import METRO_CITIES

TOPIC_PATTERNS = [  # order matters: first match wins
    ("not_reimbursable", r"\b(alcohol|liquor|beer|wine|fine|penalt|entertainment|family|spouse|movie)"),
    ("deadline", r"\b(deadline|how long|how many days|within how|last date|submit(?:ting)? (?:a )?claim|time limit|window)"),
    ("payout", r"\b(when will i (?:get|receive)|payout|payment time|credited|how soon|when (?:do|will) (?:i|you|finance) (?:get|pay)|reimbursed? (?:to me )?(?:within|take))"),
    ("approval", r"\b(approv|who signs|department head|dept head|sanction)"),
    ("receipt", r"\b(receipt|invoice|proof|bill needed|need a bill)"),
    ("air", r"\b(flight|air ?ticket|airfare|business class|economy|airline|fly)"),
    ("hotel", r"\b(hotel|stay|lodging|accommodation|room)"),
    ("cab", r"\b(cab|taxi|uber|ola|auto ?rickshaw|airport (?:transfer|drop|pickup)|ride)"),
    ("mobile", r"\b(mobile|phone|internet|broadband|wi-?fi|data plan|recharge)"),
    ("meals", r"\b(meal|food|lunch|dinner|breakfast|eat|snack)"),
]
AMOUNT_RE = re.compile(r"(?:₹|rs\.?\s*|inr\s*)\s*([\d][\d,]*)|\b([\d][\d,]*)\s*(?:rupees|rs\b|inr\b|₹)", re.I)

def parse_topic(text):
    t = text.lower()
    for name, pat in TOPIC_PATTERNS:
        if re.search(pat, t):
            return name
    return None

def parse_grade(text, expecting=False):
    m = re.search(r"\bgrade\s*[-:]?\s*([abc])\b", text, re.I)
    if m: return m.group(1).upper()
    m = re.search(r"\b(?:i am|i'm|im|am i|my grade is|grade is)\s*(?:in\s*)?(?:a\s+)?([abc])\b", text, re.I)
    if m: return m.group(1).upper()
    if expecting:  # bare reply such as "B" after the assistant asked for the grade
        m = re.fullmatch(r"\s*([abc])\s*[.!]?\s*", text, re.I)
        if m: return m.group(1).upper()
    return None

def parse_city_type(text):
    t = text.lower()
    if re.search(r"non[- ]?metro|tier[- ]?[23]|small town|smaller city|not a metro", t): return "non-metro"
    if re.search(r"\bmetro\b", t): return "metro"
    for c in METRO_CITIES:
        if re.search(rf"\b{c}\b", t): return "metro"
    if re.search(r"\b(mysuru|mysore|nagpur|jaipur|indore|kochi|coimbatore|lucknow|bhopal|mangaluru|hubballi|nashik|surat)\b", t): return "non-metro"
    return None

BARE_AMOUNT_RE = re.compile(r"\b(?:was|cost|costs|costed|paid|spent|bill(?:ed)?|came to|total(?:l?ed)?|of|for)\s+([\d][\d,]{2,})\b(?!\s*(?:days?|hours?|km|kms|%|nights?|working))", re.I)

def parse_amount(text):
    m = AMOUNT_RE.search(text)
    if m: return int((m.group(1) or m.group(2)).replace(",", ""))
    m = BARE_AMOUNT_RE.search(text)    # "my cab was 1500" (no currency sign)
    return int(m.group(1).replace(",", "")) if m else None


def parse_multi_claims(text):
    """Return ordered [(topic, amount_or_None), ...] for messages mentioning multiple policy topics."""
    segs = [s.strip() for s in re.split(r"(?:\s*[,;\n]+\s*|\s+\band\b\s+)", text) if s.strip()]
    items = []
    seen = {}
    for seg in segs:
        low = seg.lower()
        seg_topics = []
        for name, pat in TOPIC_PATTERNS:
            m = re.search(pat, low)
            if m:
                seg_topics.append((m.start(), name))
        if not seg_topics:
            continue
        seg_topics.sort()
        if len(seg_topics) == 1:
            t = seg_topics[0][1]
            amt = parse_amount(seg)
            if t not in seen:
                seen[t] = len(items)
                items.append((t, amt))
            elif amt is not None:
                items[seen[t]] = (t, amt)
        else:
            for i, (pos, t) in enumerate(seg_topics):
                nxt = seg_topics[i + 1][0] if i + 1 < len(seg_topics) else len(seg)
                amt = parse_amount(seg[pos:nxt])
                if t not in seen:
                    seen[t] = len(items)
                    items.append((t, amt))
                elif amt is not None:
                    items[seen[t]] = (t, amt)
    return items

@dataclass
class ConvState:
    topic: str = None
    grade: str = None
    city_type: str = None
    amount: int = None
    awaiting: list = field(default_factory=list)   # facts the assistant asked for last turn
    pending_claims: list = field(default_factory=list)  # [(topic, amount), ...] for multi-item follow-ups

    def update(self, text):
        topic = parse_topic(text)
        amount = parse_amount(text)
        if topic and topic != self.topic:
            self.topic = topic
            self.amount = None           # a new topic starts a new amount
        g = parse_grade(text, expecting="grade" in self.awaiting)
        if g: self.grade = g
        c = parse_city_type(text)
        if c: self.city_type = c
        if amount is not None: self.amount = amount
        return self

    def facts(self):
        return {"grade": self.grade, "city_type": self.city_type}

    def summary(self):
        parts = [f"topic={self.topic}", f"grade={self.grade}", f"city_type={self.city_type}"]
        if self.amount is not None: parts.append(f"amount=₹{self.amount}")
        return "; ".join(parts)
