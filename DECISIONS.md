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

## Two ways to talk to the customer, one harness

Not built yet, but decided. Sarvam Voice Agents will run the voice calls, because it already
handles turn-taking, interruptions, languages and phone lines. Our own text agent will show the
loop, the memory and the limits in code we can explain, and will run most of the tests.

Both use the same tools, rules and bank systems. The rules sit inside the tools, so they hold
whichever agent is talking. The cost of this choice is two agents to test, so both will share one
set of instructions.

If Sarvam Voice Agents does not work on our account, we will add speech to the text agent.

## The case graph lives in the database, not in LangGraph

Not built yet, but decided. A case moves through stages over several days, such as called,
promised, kept or broken. That is a graph, and we will write it as one short table of allowed moves.

LangGraph could do this too, and it can save a case for days. We are not using it for two reasons:

- **The bank's record must own the stage.** LangGraph keeps its own saved state, which would be a
  second copy to keep in step with the collections system.
- **No model chooses the next stage.** Payments, staff and dates move a case. LangGraph helps most
  when model steps branch and hand over to each other.

We would choose LangGraph if one case needed several model steps with branches and a pause for
human approval.
