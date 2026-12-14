import math, re

def estimate_tokens(text: str) -> int:
    """Rough estimate (about 4 characters per token). Real API usage numbers replace this when available."""
    return max(1, math.ceil(len(text) / 4)) if text else 0

NUM_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")

def numbers_in(text: str) -> set:
    """All numbers in text as floats; clause references like §2.1 are removed first."""
    text = re.sub(r"§\s*\d+(?:\.\d+)?|\bv\d+\b", " ", text)   # drop clause refs (§2.1) and version tags (v2)
    out = set()
    for m in NUM_RE.finditer(text):
        try:
            out.add(float(m.group().replace(",", "")))
        except ValueError:
            pass
    return out
