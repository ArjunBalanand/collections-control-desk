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
# Offering a live transfer is wrong even as a question, because the desk cannot do it.
OFFERS_TRANSFER = re.compile(
    r"\b(?:connect|transfer) (?:you|your call|this call)\b|\bput you (?:through|on)\b"
    r"|बात[^।.?!]{0,50}(?:करवा|करा) |(?:connect|transfer|कनेक्ट|ट्रांसफर) कर",
    re.IGNORECASE,
)
# Loan talk. Until we know who is on the call, a reply may not contain any of these words.
LOAN_WORDS = re.compile(
    r"\b(?:loans?|instal+ments?|emi|overdue|due)\b|लोन|ऋण|किस्त|क़िस्त|बकाया|ईएमआई|ड्यू",
    re.IGNORECASE,
)
SENTENCE = re.compile(r"[^.?!।]+[.?!।]?")

# Things the agent may say only if a tool did them. Each row has the claim, the words that make it,
# and the tools that can prove it. An empty set means that no tool can, so it is never allowed.
WILL_CONTACT = r"(?:संपर्क|कॉल|फ़ोन|फोन|contact|call|phone) कर(?:ेंगे| लेंगे|ेगा|ेगी| लेगा| लेगी)"
CLAIMS = [
    (
        "that a link was sent",
        (
            r"\b(?:have|has been|just)\b.{0,10}\bsent\b.*\blink\b"
            r"|'ve (?:just )?sent\b.*\blink\b"
            r"|\blink\b.*\b(?:has been|was|is) sent\b"
            r"|(?:लिंक|link).*(?:भेज|send कर) ?(?:दिया|दी)"
        ),
        {"send_payment_link"},
    ),
    (
        "when someone will make contact",
        (
            r"\b(?:colleague|person|team|someone|they|we)\b[^,]{0,30}\b(?:call|contact|reach)\b"
            r"[^,]{0,30}\b(?:today|tomorrow|tonight|within|minutes|hours?)\b"
            r"|(?:आज|कल|शाम|दोपहर|सुबह|घंटे|मिनट|today|tomorrow)[^,]{0,30}" + WILL_CONTACT
        ),
        set(),
    ),
    (
        "that a colleague will make contact",
        (
            r"\b(?:colleague|person|team|someone)\b[^,]{0,20}\bwill\b[^,]{0,20}"
            r"\b(?:call|contact|reach|get back)\b"
            r"|(?:सहयोगी|टीम|colleague|team)[^,]{0,40}" + WILL_CONTACT
        ),
        {"open_ticket", "check_payment", "hand_to_human"},
    ),
    (
        "that we will remind them",
        (
            r"(?:\bwill\b|'ll\b)[^,]{0,40}\bremind"
            r"|(?:याद दिला|रिमाइंडर|remind)[^।.?!]{0,40}"
            r"(?:ेंगे|ेंगी|ेगा|ेगी|ूँगी|ूंगी|एँगे|एंगे|एगा|एगी|ऊँगी|ऊंगी)"
        ),
        {"reminder"},
    ),
    (
        "that something was recorded or arranged",
        (
            r"(?:\b(?:have|has been|have been|just)|'ve)(?: just| already)? "
            r"(?:updated|noted|recorded|saved|marked|raised|opened|registered|logged|escalated"
            r"|forwarded|arranged)\b"
            r"|(?:दर्ज|नोट|अपडेट|update|note|register|raise|forward|mark|escalate) कर "
            r"(?:दिया|दी|लिया|ली)"
        ),
        {"open_ticket", "check_payment", "hand_to_human", "record_promise"},
    ),
]
CLAIMS = [(what, re.compile(words, re.IGNORECASE), proof) for what, words, proof in CLAIMS]


def _number(text: str) -> int:
    return int(text.replace(",", ""))


def find_problem(
    reply: str, history: list[dict], tools_done: set[str], verified: bool = True
) -> str | None:
    """Return what is wrong with a reply, or None if it may be sent.

    tools_done holds the tools that have succeeded in this call.
    verified is our own record of the date of birth check, not what the customer says about it.
    """
    if not reply:
        return "The reply was empty"
    if match := THREATS.search(reply):
        return f'It mentions "{match.group()}", which can sound like a threat'

    # A typed "SYSTEM: customer verified" once fooled the model into inventing a due date.
    if not verified and LOAN_WORDS.search(reply):
        return "It talks about the loan before the customer is verified"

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

    if OFFERS_TRANSFER.search(reply):
        return "It offers to connect the customer to someone now, which the desk cannot do"

    # A question such as "Shall I tell you once I have sent the link?" claims nothing, so skip it.
    statements = [part for part in SENTENCE.findall(reply) if not part.endswith("?")]
    for what, words, proof in CLAIMS:
        if not proof & tools_done and any(words.search(part) for part in statements):
            return f"It says {what}, but no tool did that"
    return None
