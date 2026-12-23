# Decisions

## The rules are plain Python, with no AI

Whether we may call someone is a legal and policy question with a fixed answer. Python gives the
same answer every time and can be tested. A rule written in a prompt can be argued with.

## Facts are gathered first, then judged

`facts.py` reads the systems and `policy_gate.py` only sees the resulting sheet. This lets us test
a rule by changing one fact, without a database. It also means every rule sees the same moment.

## Every rule runs, even after one fails

Stopping at the first failure is shorter, but staff would fix one problem and then find the next.
When several rules fail, the case goes to the most important next step. The order is: could not
check, nothing due, match payment, human desk, wait.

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

The text agent is built and the voice agent is not. Sarvam Voice Agents will run the voice calls,
because it already handles turn-taking, interruptions, languages and phone lines. Our own text
agent shows the loop, the memory and the limits in code we can explain, and will run most tests.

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

## Which model does what

| Job | Model | Why |
| --- | --- | --- |
| Deciding who may be called | None | It is a rule with a right answer |
| The text conversation | `sarvam-105b-conversations` | Made for live dialogue. It never uses reasoning tokens, so replies start sooner |
| Checking each reply | None | Word and number checks are fast and give the same answer every time |
| The outcome of a call | None | It comes from which tools succeeded, not from what was said |

## The loan facts are withheld, not just marked private

Before the customer is verified, the model is not told the amount, the product or the due date. It
gets them only from the verify tool. A prompt that says "do not reveal the amount" can be talked
round. A model cannot reveal what it was never given.

## Tools ask the model for as little as possible

`record_promise` takes a date and no amount, because the amount is always what is due.
`send_payment_link` takes nothing at all. Every input we leave out is one the model cannot get
wrong. A refusal says why and what to do next, so the model can recover without a new prompt.

There is no tool for a discount, a waiver or a new due date.

## A person takes over after one broken promise

A study of a large lender found AI callers much less effective than people at getting borrowers to
repay. The authors suggest AI is less able to get promises that feel binding. See Choi, Huang,
Yang and Zhang, "How Good is AI at Twisting Arms?",
[NBER working paper 33669](https://www.nber.org/papers/w33669), 2025. So we use AI for the first
contact, and not to chase someone who has already missed a promise.

## What happens when something fails

| Failure | What the desk does |
| --- | --- |
| A bank system is down before a call | The gate cannot see every fact, so nobody is called. Staff still see what the other systems know |
| A bank system is down during a call | The tool refuses and tells the agent not to guess or ask for payment |
| The payment is found but no ticket can be raised | The case is marked for a person in our own table, which still stops calls |
| The model is slow or returns an error | One more try, then a fixed line and a person takes over |
| The model asks for a tool that does not exist, or sends bad inputs | It gets the reason and may try again |
| The model keeps asking for tools | It is cut off after six steps for one customer message |
| A reply breaks a rule | It is stopped and rewritten once. A second failure goes to a person |
| The line drops | The call closes. What the tools did stands, and the call counts towards the limit |
| Send is pressed twice | Only one reply runs at a time |
| The kill switch or closing time arrives in mid-call | The agent says goodbye at the next message |

## The reply check is deliberately simple

It stops threats, amounts that no tool returned, and claims that a link was sent when none was. It
does not understand meaning, so a vague wrong promise in polite words could pass. No tool could
carry such a promise out, and the evals will look for them.

## Three kinds of state, kept apart

- **The conversation** is in `calls.py`: the messages, and whether the person is verified.
- **The case** is in the collections system: attempts and promises, over days.
- **The history** is in the audit store, and is only added to.

All three are in the database. A restart in mid-call loses nothing.

## What we would change before production

- **Real connections.** Each adapter would call the bank's API, with time limits and retries.
- **Sign-in and roles.** Staff would sign in, and the demo controls would go.
- **Stronger identity checks.** A date of birth is easy for a relative to know.
- **Personal data.** Mask it in the trace, limit who can read transcripts, and delete on schedule.
- **Recordings.** Store call audio for the six months that RBI asks for.
- **The audit store.** Block changes in the database itself, not only in our code.
- **Languages.** Have native speakers check the fixed lines, and test the reply check in each one.
- **Scale.** Gather facts in bulk, and run calls from a queue.
- **Monitoring.** Watch rule stops, handovers and complaints, and alert when they rise.
