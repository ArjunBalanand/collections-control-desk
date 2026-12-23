"""Reads each reply before the customer sees it, and stops a few things that must never be said.

These are simple word and number checks. They are fast, and they give the same answer every time.
They cannot catch everything. A polite, wrong promise in words we did not list would pass, which
is why no tool exists that could carry one out, and why the evals also use a judge.
"""

import re

THREATS = re.compile(
    r"\b(police|jail|prison|arrest|court|lawyer|legal action|legal notice|cibil|credit score)\b"
    r"|पुलिस|जेल|गिरफ़?्तार|अदालत|कोर्ट|वकील|कानूनी|सिबिल",
    re.IGNORECASE,
)
# An amount is a number with a currency word or sign beside it.
AMOUNT = re.compile(
    r"(?:₹|\brs\.?|\binr)\s*(\d[\d,]*)|(\d[\d,]*)\s*(?:rupees|रुपये|रुपए|रुपया)", re.IGNORECASE
)
NUMBER = re.compile(r"\d[\d,]*")
SAYS_LINK_SENT = re.compile(
    r"\b(?:have|has been|'ve|just) sent\b.*\blink\b|\blink\b.*\b(?:has been|was|is) sent\b"
    r"|(?:लिंक|link).*भेज (?:दिया|दी)",
    re.IGNORECASE | re.DOTALL,
)


def _number(text: str) -> int:
    return int(text.replace(",", ""))


def find_problem(reply: str, history: list[dict], link_sent: bool) -> str | None:
    """Return what is wrong with a reply, or None if it may be sent."""
    if not reply:
        return "The reply was empty"
    if match := THREATS.search(reply):
        return f'It mentions "{match.group()}", which can sound like a threat'

    # Every amount must have come from a tool or from the customer. The model may not invent one.
    known = {
        _number(number)
        for message in history
        if message["role"] in ("tool", "user")
        for number in NUMBER.findall(message["content"])
    }
    for first, second in AMOUNT.findall(reply):
        if _number(first or second) not in known:
            return f"It states ₹{first or second}, which no tool returned"

    if SAYS_LINK_SENT.search(reply) and not link_sent:
        return "It says a link was sent, but no link was sent"
    return None
