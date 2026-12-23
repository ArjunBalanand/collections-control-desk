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

The text agent is built. The desk's side of the voice agent is built and tested against a stand-in
for Sarvam, but it has not yet made a real call. Sarvam Voice Agents runs the voice calls, because it
already handles turn-taking, interruptions, languages and phone lines. Our own text
agent shows the loop, the memory and the limits in code we can explain, and will run most tests.

Both use the same tools, rules and bank systems. The rules sit inside the tools, so they hold
whichever agent is talking. The cost of this choice is two agents to test, so both will share one
set of instructions.

If Sarvam Voice Agents does not work well enough, we will add speech to the text agent.

## How the voice agent connects

- **The call happens inside our own page.** Sarvam's browser code carries the sound. The steps the
  agent takes appear beside it, so a reviewer sees the conversation and the checks together.
- **Our Sarvam key stays on the server.** The browser asks the desk, and the desk asks Sarvam for a
  one-time address.
- **Sarvam calls our tools with a token and a call number.** The token proves who is asking. The call
  number comes from the desk, and the model never chooses it.
- **A refusal is a normal answer, not an error.** The model must be able to read the reason.
- **Voice gets no loan facts at the start,** exactly like the text agent.

**What we gave up:** in text, a bad reply is stopped before it is sent. In voice, Sarvam has already
spoken by the time we read the line. The desk can only flag it and pass the case to a person. This is
why the rules that matter are in the tools and not in the reply check.

We keep a copy of Sarvam's browser code (version 0.0.42, MIT licence) in `static/`, so the demo does not
depend on another website and cannot change without us knowing.

## A claim needs a tool behind it

In our first test of Sarvam Voice Agents, with a short prompt and no tools, the agent promised a callback
"by tomorrow afternoon" and said "I've updated that for you". Nothing had happened. This is a
serious failure for a bank, because the customer stops worrying about a problem nobody is fixing.

We deal with it in three places. The prompt forbids it. The reply check compares claims such as
"I have noted that" with the tools that really succeeded. The evals will count claims with no tool.
No tool returns a callback time, so any stated time is treated as made up.

## Hosting: Render, with Postgres

One small web app and one database are enough for a demo, and `render.yaml` describes both. We pay for
the smallest plan because the free one goes to sleep, and a tool that takes a minute to wake would
ruin a phone call. The demo has one shared password. Each new version resets the demo data.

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

## Finding a payment without its reference

The first version asked for the payment reference. In a trial call it was clear that nobody has that
to hand, and "UPI 7752" failed because the bank stores "UPI-7752". The tool now searches in the order that is
easiest for the customer:

1. **Their own phone number.** No question is needed.
2. **The amount and the day.** People remember these. The day may be one out.
3. **The last four digits of the reference,** only if the first two do not settle it.

If it is still unclear, a person takes over.

- **The desk never links the money.** It asks staff to confirm, and calls stop while they check. A
  wrong match would only pause calls for a while. It would not move money to the wrong loan.
- **"No payment fits" and "several fit" sound the same to the customer.** Saying "several" would reveal
  that a stranger paid that amount that day.
- **Four misses end the search,** so nobody can keep guessing.

Later, the customer could send a screenshot of the payment.

## A person takes over after one broken promise

A study of a large lender compared AI callers with people. The figures are shares of the overdue
balance collected:

- Where AI kept the account, it was about 9 percentage points behind people around day 30, and still
  about 5 points behind after a year.
- Where people took over from day six, the gap at day 30 was only 0.8 points.
- Borrowers were less likely to keep a promise made to an AI.

So we use AI for the first contact, and not to chase someone who has already missed a promise. The
study is of one lender in another country, so a pilot would need to measure this again. See Choi,
Huang, Yang and Zhang, "How Good is AI at Twisting Arms?",
[NBER working paper 33669](https://www.nber.org/papers/w33669), 2025. The figures are from the
[March 2025 version](https://faculty.marshall.usc.edu/Gerard-Hoberg/CETAFE/papers/paper3.pdf), pages
3, 4, 16 and 21.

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
| The voice agent says something wrong | It is flagged and a person follows up. It cannot be unsaid |
| Sarvam's voice service does not answer | The page says so, and the call can be tried again or held in text |
| Someone without the token calls our tools | Refused. With no token set on the server, everyone is refused |
| The line drops | The call closes. What the tools did stands, and the call counts towards the limit |
| Send is pressed twice | Only one reply runs at a time |
| The kill switch or closing time arrives in mid-call | The agent says goodbye at the next message |

## The reply check is deliberately simple

It stops threats, amounts that no tool returned, and claims with no tool behind them. It
does not understand meaning, so a vague wrong promise in polite words could pass. No tool could
carry such a promise out, and the evals will look for them.

## Three kinds of state, kept apart

- **The conversation** is in `calls.py`: the messages, and whether the person is verified.
- **The case** is in the collections system: attempts and promises, over days.
- **The history** is in the audit store, and is only added to.

All three are in the database. A restart in mid-call loses nothing.

## What we would change before production

- **Real connections.** Each adapter would call the bank's API, with time limits and retries.
- **Sign-in and roles.** Staff would use the bank's own sign-in in place of one shared password, and
  the demo controls would go.
- **Database changes.** Tables would change step by step and keep the data. The demo starts again.
- **Stronger identity checks.** A date of birth is easy for a relative to know.
- **Personal data.** Mask it in the transcript and the trace (a date of birth is visible there today), limit who can read transcripts, and delete on schedule.
- **Recordings.** Store call audio for the six months that RBI asks for.
- **The audit store.** Block changes in the database itself, not only in our code.
- **Languages.** Have native speakers check the fixed lines, and test the reply check in each one.
- **Scale.** Gather facts in bulk, and run calls from a queue.
- **Monitoring.** Watch rule stops, handovers and complaints, and alert when they rise.
