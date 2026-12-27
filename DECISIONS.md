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

Both agents are built. On 26 December 2026 the voice agent made its first real calls in the browser, and
each of the six tools worked on at least one of them. That is a handful of calls with one tester, so
it shows that the connection works and not how reliable it is. No call has gone over a phone line. Sarvam Voice Agents runs the voice calls, because it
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
- **Every tool answer is repeated in one field, `result`.** Voice Agents shows the model only the fields
  named in its settings. In a first real call we had named none. The agent knew the check was done
  but, as far as we can tell, saw no details, and said 15,000 rupees due on 28 December. The truth was 18,200
  due on 12 December. The reply check flagged the amount for a person. It does not check dates, so it missed that.
- **Our code works out the calendar, not the model.** In a real call it took "Monday" as 29 December. It was
  the 28th, the customer agreed, and the wrong day was saved. Both agents now get a list of the next seven days.
- **The agent must give the result before it hangs up.** In the same call it saved the promise, sent the link and
  ended the call in one turn, with no goodbye. That is now an instruction, so it can still be ignored.
  Before production, count the calls that end this way.
- **Two things still go wrong by voice.** The agent sometimes starts before the customer has finished, even on
  Sarvam's most patient setting. And it told a customer who had lost their job "please don't worry about the
  payment right now", which could sound as if the payment is no longer due. Only a person can change that.
  The instructions now forbid it, which makes it less likely and not impossible.
- **A problem the customer mentions is not lost if the agent forgets it.** In a real call the customer said
  they had lost their job before the identity check. The ticket was refused, correctly, and the agent
  never came back to it. Now the identity check reminds the agent. If the call still ends without the
  ticket, our code passes the case to a person, which stops further calls. This works only if the agent tried to
  open the ticket at least once.
- **A call where nothing was done goes to a person.** In a later call the agent said "I will take a moment to
  pass this information to my team" and never tried a tool, so the rule above saw nothing. Now, if the
  customer was verified and the call ends with nothing done, a person reads it. We check what the agent did and
  not what it said, so this works in any language. The cost is that some harmless calls also go to a person, and
  no more calls are made until they have looked. One gap is left: if the agent did one thing, such as sending
  a link, and forgot another, only the transcript shows it.
- **A customer who asks for a person is not lost if they give no date of birth.** On 27 December 2026 we replayed this
  seven times on the real text model. It kept asking for the date of birth, and no call reached a person. The tool's
  description now says that no date of birth is needed. Also, if an unverified customer has spoken at least twice and
  the call ends with nothing done, our code passes it to a person. Someone else who picks up is left out of this.
  The same day it worked in a real voice call, where the customer went quiet before the identity check.
- **A quiet customer gets time to answer.** Sarvam's setting asked "are you still on the call?" after 5 seconds and then
  hung up, which is too quick for someone looking for a payment reference. We set it to 15 and 30 seconds, which are our
  choices. In a real call it still hung up right after the last message. These settings live in Sarvam, not in this repo.
- **The exact handover sentence sounded cold.** In a real voice call it was all the agent said to a customer who could pay
  only part. The tool's answer now asks for a few kind words first. In 20 replays on the text model, "soon" came back once.
- **Two wrong dates of birth go to a person, whatever the agent does.** The code always refused a third try, but it
  only asked the agent to hand over. A test of our own showed that if the agent forgot, nothing leaked, but nobody was
  told and the customer could be called again. Now the code passes the case on at the second wrong date. The tries are
  counted for each call, not across calls.
  On 27 December 2026 this worked in a real voice call: two wrong dates, and the case went to a person.
- **Our record can miss the goodbye.** On 27 December 2026 the agent hung up as it said goodbye. The customer
  heard it, but the line never reached our page, so it was not saved or checked. Sarvam's own call log has it. We left
  this alone, because changing how calls end could break calls that work. Before production, Sarvam should send
  its full transcript when a call ends. The desk can receive that, but it is not switched on or tested.
- **The desk saves the greeting when the call connects.** Sarvam does not send it back, and it is the
  line that says this is an AI and the call is recorded. The record shows what we asked Sarvam to play.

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
"I have noted that" with the tools that really succeeded. The judge in the evals looks for claims with no tool.
No tool returns a callback time, so any stated time is treated as made up.

## Hosting: Render, with Postgres

One small web app and one database are enough for a demo, and `render.yaml` describes both. We pay for
the smallest plan because the free one goes to sleep, and a tool that takes a minute to wake would
ruin a phone call. The demo has one shared password. Each new version resets the demo data.

## No case graph, and no LangGraph

We first planned a graph of stages for each case, such as called, promised, kept and broken. We did not
need it. A stored stage can go out of date: the case says "promised" while the money has already come.
Instead, the desk reads the facts again each time and works out the next step from them. The only thing
stored is the promise itself, which is open, kept, broken or replaced.

LangGraph could hold such stages for days, and it helps when several model steps branch and hand over to
each other. Here one model talks, and plain rules decide everything else. We would choose LangGraph if one
case needed several model steps with branches and a pause for approval in the middle.

## A promise is checked by date and money, not by AI

`follow_up.py` runs once each morning. Whether money came is a fact, so no model is asked. If a bank system
is down, it decides nothing and looks again the next day. A promise is not called broken while a payment is
waiting to be linked, because that money may be theirs.

## A later day is accepted, with a reminder call

**This was Arjun's decision.** The first version refused any promise more than seven days away. But a customer
who says on the 20th, "My salary comes on the 1st, I'll pay then," is being honest. Refusing pushes them to
name a day they cannot keep, and a broken promise is worse for everyone than a later one.

So for a day more than a week away:

1. The agent says it is better to pay sooner, and asks once. The tool insists on this, so the model cannot
   skip it.
2. If the customer cannot, the day is saved and one reminder call is arranged, two days before.
3. On that call, the agent reminds them and asks if anything has changed.

The agent may mention a reminder only when one was arranged. The reply check stops it otherwise. The
reminder passes through every other rule, so it counts towards the daily and weekly limits. If a rule
holds it that day, the desk tries again until the promised day. A call that is cut short still counts as the
reminder.

**Two details were added by Claude, and Arjun has not confirmed them:**

- If the loan would be more than 30 days late by that day, a person decides. This is checked first, so
  the agent never offers to accept a day and then has to take it back.
- The reminder is two days before, which leaves a day to sort out a problem.

**Not built: part payments.** The payment link and the promise are always for the full amount. Taking part
of it would mean the model passes an amount to a tool, and the bank must first decide the smallest part it
accepts and what happens to the rest. If a customer offers a part, the agent should hand over to a person.

On 27 December 2026 the text agent did not. It asked for a day, and recorded a promise for the full amount. Replayed on
the real model with the same instructions, it handed over 15 times out of 15, so this is rare and hard to
rule out. Two changes followed. The tool descriptions now say what to do with a part payment, which we cannot show made a
difference. And in some replays the agent handed over and then recorded a promise anyway, so code now refuses a promise
once a person has the case. The evals have no story about a part payment, so their scores do not test this.

## The agent finds a payment, and only a person links it

Linking money to the wrong loan is hard to undo, and someone must be answerable for it. So the agent has no
tool for it. On the human desk, a person confirms with their name, and the audit store keeps it.

- **The desk adds no rules of its own.** It lists the cases that the policy gate has already held.
- **"Not their payment" does not restart calls.** The customer still believes they paid. The case becomes a
  dispute, so the AI cannot ring and ask for the money again.

## Evals: code checks what was done, a model checks what was said

Fifteen pretend customers, played by a model, talk to the real agent. The tests show that our code is right
whatever the model says. The evals show whether the model itself does a good job.

- **Code scores the actions,** because there is a right answer: which tools ran, and what was said before
  the customer was verified.
- **A judge model scores the words,** because "respectful" and "clear" have no exact test.
- **The main judge comes from another company.** The agent and the pretend customer are Sarvam models, so
  a Sarvam judge may share their blind spots. GPT's verdict counts, and Sarvam's is shown beside it.
  Without an OpenAI key, Sarvam judges alone. Only made-up conversations are sent to OpenAI. For a
  bank's real calls, the judge would have to run where the bank's data is allowed to go.
- **A person checks the judges.** They mark each call before the page shows what the judges said, so that
  the judges cannot sway them. The page then shows how often each judge agreed with the person.
- **Results are saved for each prompt version,** so a change to the prompt can be compared with the last one.

**What the first marked round taught us (25 December 2026).** Arjun marked all fifteen v5 calls before
seeing the judges' answers. GPT and Sarvam each agreed 11 times out of 15. But GPT also failed all three
calls that Arjun failed, and Sarvam failed none of them. So GPT stays the main judge, and its reasons are still
read, because it is sometimes too strict. Fifteen calls are a first check, not proof.

Most faults came from what our tools told the agent, so most fixes are there and not in the prompt:

- A first search that finds nothing no longer lets the agent say the payment is missing.
- A customer who has no payment reference is not asked for it.
- A loan that is not due yet is described that way, and not as "0 days late".
- After a handover, the agent is told that it does not know when the colleague will call.
- In a dispute, the agent says it cannot explain the amount. It does not promise that nobody will ask for
  payment, because this desk cannot speak for the whole bank.
- The note to a colleague should leave out the date of birth.

**What happened next.** On the same questions, v4 passed 5 calls, v5 passed 8 and v6 passed 9. The brother's
story changed for v6, and the pretend customers say different things each time, so this is not proof. We
agreed to run v6 once and stop. Reading its calls showed what is still wrong:

- The agent still said "soon" in two calls, although the tool told it not to.
- It still wrote a date of birth in a note to a colleague. So code now removes birth dates from notes
  and tickets. The saved conversation still has it, because the customer said it there.
- It told one customer that calls about the payment would not come again. Both judges missed this.
- It told a customer's brother that it would pass on a request, which no tool did.
- It said it had noted a payment day that the tool had refused to save.
- The earlier check for a day that is too late was not tried, because that call went another way. Only our
  tests cover it. Nor do we know if the agent follows a customer into English before being asked.

**Two more runs (27 December 2026).** The code had changed, so we ran v6 again. It passed 7 of 15, although we had not
worked on its wording since the 9. Ten of the fifteen stories changed result, so one run says little. In both
runs the agent said "soon" about a colleague's call. We had told it what not to say, so now the tool gives it the sentence
to say. In a small test, "soon" fell from 6 of 14 handovers to 1 of 14. The next run passed 11 of 15.

- **In all three runs the agent took the right action in every call,** 45 out of 45. What varies is its wording.
- **We cannot say that the new sentence caused the 11.** The score moves by a few points without any change.
- **What still fails** is mostly a promise that is a little too strong, such as "a colleague will clarify the amount".
  "Soon" was still said in one call.
- **Before production,** we would write many new stories, run each several times, and have people mark a sample.

The third run was before the change for customers who ask for a person without giving a date of birth. We checked that
separately, on the real text model: 14 of 14 calls were handed over.

Recorded calls would be better than pretend customers, because real people are less predictable. We have
none yet, and a bank pilot would provide them.

## Which model does what

| Job | Model | Why |
| --- | --- | --- |
| Deciding who may be called | None | It is a rule with a right answer |
| The text conversation | `sarvam-105b-conversations` | Made for live dialogue. It never uses reasoning tokens, so replies start sooner |
| Checking each reply | None | Word and number checks are fast and give the same answer every time |
| Playing the customer in evals | `sarvam-105b-conversations` | It is made for natural talk |
| Judging a call in evals | `gpt-6.2-sol` | From another company, so less likely to share the agent's blind spots |
| Second judge in evals | `sarvam-105b` | It thinks before it answers. That is too slow for a call, but fine for judging one |
| Whether a promise was kept | None | Money either came or it did not |
| The outcome of a call | None | It comes from which tools succeeded, not from what was said |

## The loan facts are withheld, not just marked private

Before the customer is verified, the model is not told the amount, the product or the due date. It
gets them only from the verify tool. A prompt that says "do not reveal the amount" can be talked
round. A model cannot reveal what it was never given.

## Tools ask the model for as little as possible

`record_promise` takes a day and no amount, because the amount is always what is due.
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
| A ticket was refused and the agent never opened it | When the call ends, the case goes to a person |
| The agent said it would help and did nothing | The same: when the call ends, the case goes to a person |
| The voice agent says something wrong | It is flagged and a person follows up. It cannot be unsaid |
| Sarvam's voice service does not answer | The page says so, and the call can be tried again or held in text |
| Someone without the token calls our tools | Refused. With no token set on the server, everyone is refused |
| A bank system is down when promises are checked | Nothing is decided. The next run looks again |
| Two people link the same payment | The first one counts, and the second is told |
| The line drops | The call closes. What the tools did stands, and the call counts towards the limit |
| Send is pressed twice | Only one reply runs at a time |
| The kill switch or closing time arrives in mid-call | The agent says goodbye at the next message |

## The reply check is deliberately simple

It stops threats, amounts that no tool returned, and claims with no tool behind them. It
does not understand meaning, so a vague wrong promise in polite words could pass. No tool could
carry such a promise out, and the judge in the evals looks for them.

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
- **Follow-up on a schedule.** The host would run it each morning. In the demo a button does.
- **Linking money.** The payment and the loan are changed together in our one database. Two real
  systems would need a way to finish or undo a half-done change.
- **Closing a case.** "Mark as dealt with" only needs a name and a note. The staff member should have to pick a
  result, such as payment found, moved from another loan, failed, or not found. If the money is still due, calls
  should restart only after a person has spoken to the customer. Today they can restart as soon as the case is closed.
- **Unanswered calls.** After five in a week, a person should look at the case. The number may have changed, or
  something may be wrong. Today the desk waits, and then may call again.
- **Old broken promises.** A broken promise should stop counting after a time the bank chooses, or when a person
  clears it. Today it counts forever, so a customer who once paid three days late always goes to a person.
- **If our own database fails.** The desk stops and no new call can start, but a voice call already running may
  carry on without its tools. A bank would need a standby database, tested backups, an alert, and a rule that the
  agent apologises and ends the call.
- **Scale.** Gather facts in bulk, and run calls from a queue.
- **Monitoring.** Watch rule stops, handovers and complaints, and alert when they rise.
