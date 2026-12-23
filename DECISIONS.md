# Decisions

## The rules are plain Python, with no AI

Whether we may call someone is a legal and policy question with a fixed answer. Python gives the
same answer every time and can be tested. A rule written in a prompt can be argued with.

## Facts are gathered first, then judged

`facts.py` reads the systems and `policy_gate.py` only sees the resulting sheet. This lets us test
a rule by changing one fact, without a database. It also means every rule sees the same moment.

## Every rule runs, even after one fails

Stopping at the first failure is shorter, but staff would fix one problem and then find the next.
When several rules fail, the case goes to the most important next step. The order is: nothing due,
match payment, human desk, wait.

## If we do not know, we do not call

A customer with no consent record goes to a person. The cost of a missed call is small, and the
cost of a wrong one is a complaint.

## Any unmatched payment stops the call

Even ₹100 from the customer's number stops it. This delays some valid calls, but asking for money
the bank already has is the mistake customers remember. A person confirms the match.

## Calls must start by 18:50

RBI allows contact from 08:00 to 19:00. A call that starts at 18:59 would run past that, so we
leave ten minutes for it to finish. RBI also allows other hours when the borrower asks for them.
We do not support that yet.

## The limits on calls per day and week are ours

RBI bars excessive calling (paragraph 454Z). The summary of the directions we read gives no number, so
2 a day and 5 in seven days are our choices. A bank would set its own.

## Money is stored in whole rupees

Decimal numbers can pick up tiny rounding errors. Whole numbers cannot. A real system would store
paise, also as whole numbers.

## We are building our own agent, not using a ready-made one

Not built yet, but decided. Sarvam Voice Agents can run a whole conversation, but then the agent
loop, its memory and its limits would sit inside that product. The task is to build the harness, so
those parts belong in this code. We will use Sarvam's models for the language and speech work.
Sarvam Voice Agents could later be a second way in, using the same tools.
