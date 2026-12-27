# Code tour

This follows one customer through the code, then goes through every file. Read it with the code
open beside it. The comments in the code say why each part is there. This page also explains the
Python.

## Follow Priya through the code

Priya Nair owes ₹4,850 and looks 9 days late. She has already paid by UPI, but the payment was
never linked to her loan. This is what happens when you open the worklist.

1. **Your browser asks for the page `/`.** In `app.py`, the line `@app.get("/")` says which
   function answers: `show_worklist`.
2. **`show_worklist` calls `worklist.build`.** That function goes through all 12 cases and calls
   `judge` on each.
3. **`judge` calls `gather("CASE02")`** in `facts.py`. It goes from the case to the loan `LN02`,
   and from the loan to the customer `CU02`. It then asks each bank system one or two questions.
4. **The payments hub finds the money.** `unmatched_from` looks for payments with no loan, sent
   from Priya's phone number. It finds `UPI-7741`, for ₹4,850.
5. **`gather` returns the fact sheet.** For Priya, three of the lines are:

   ```
   amount_due       = 4850
   days_late        = 9
   unmatched_amount = 4850
   ```

6. **`judge` passes the sheet to `decide`** in `policy_gate.py`. All twelve rules run. Eleven pass.
   `_no_unmatched_payment` fails, and asks for the next step "Match payment".
7. **`decide` picks the next step.** Only one rule failed, so the answer is "Match payment".
8. **The page shows it.** `worklist.html` writes one table row for each case.

Now set the time to 19:05. For Priya two rules fail: the payment rule and the hours rule. "Match
payment" is above "Wait" in the `NextStep` list, so it wins. That is why her row does not change.

## Python you will meet

| You see | It means | Example here |
| --- | --- | --- |
| `def` | A function: a named set of steps | `def decide(facts, policy)` |
| `class` | A kind of thing, with its data and its functions together | `class PaymentsHub` |
| `self` | "This particular one". It is how a class's functions reach its own data | `self.session` |
| `@dataclass` | A class that is mostly a form with named boxes | `CaseFacts` |
| `frozen=True` | The form cannot be changed once filled in | `CaseFacts`, `BankPolicy` |
| `x: int` | A label saying what kind of value `x` holds | `amount_due: int` |
| `str \| None` | Text, or empty | `care_flag: str \| None` |
| `f"..."` | Text with values dropped into the braces | `f"₹{amount:,} is due"` |
| `[f(x) for x in list]` | Do `f` to each item and collect the results | `worklist.build` |
| `if` / `elif` / `else` | Try one test after another. Only the first that is true runs | `reason` in most rules |
| `@app.get("/")` | A tag on the function below: use it for this address | `app.py` |
| `with ... as x:` | Open something, use it, and close it safely even after an error | `SessionLocal.begin()` |
| `yield` | Hand something over, wait, then come back and finish | `get_session` |
| `raise` | Stop here and report a problem | `raise MissingRecord` |
| `_name` | For use inside this file or class only | `_within_hours` |

## Database words

- **Table:** like a sheet in Excel. Each table is a class with a `__tablename__`.
- **Row:** one object made from that class, such as `Customer(id="CU02", name="Priya Nair")`.
- **Primary key:** the column that identifies a row. No two rows share one.
- **Foreign key:** a column that must match a row in another table. An instalment must belong to a
  real loan.
- **Session:** one piece of work with the database. Either everything in it is saved or nothing is.
- **`select(...).where(...)`:** a question to the database. `select(Ticket).where(...)` reads as
  "give me the tickets where...".

## Every file

### The numbers and the database

**`bank_policy.py`** holds the limits a bank would set. The rules read them from here, so changing
a limit never means editing a rule.

**`db.py`** connects to the database. `Base` is the parent of every table class, which is how one
command can create all the tables. `make_engine` uses Postgres when `DATABASE_URL` is set, and
otherwise a file on your laptop.

### The bank systems, in `systems/`

Every file has the same two parts. First come the **tables**, then the **adapter**. The adapter is
the only way in, so a real bank API could replace its insides without changing the other files.

| File | What it stores | What the adapter answers |
| --- | --- | --- |
| `loans.py` | Loans and instalments | How much is due? Since when? |
| `payments.py` | Money received | Is there unmatched money from this phone number? |
| `crm.py` | Name, phone, language, care flag | Who is this customer? |
| `consent.py` | Who accepts calls | Yes, no, or no record? |
| `collections.py` | Cases, call attempts, promises | How many calls lately? Is a promise open? |
| `grievance.py` | Disputes, complaints, hardship | Is a ticket open? |
| `outage.py` | Nothing. It lets the demo switch a system off | Is this system up? |
| `audit.py` | What the desk did and why | What happened on this case? |
| `settings.py` | Kill switch and demo clock | Is calling paused? What time is it? |

`settings.py` belongs to our desk and not to the bank. It is in this folder because it is also
stored in the database.

### The thinking

**`facts.py`** is step 1. `CaseFacts` is the form and `gather` fills it in. If a loan or customer
is missing, it stops with an error. If a bank system is down, `still_known` reads what the others can
still tell us, only to show it on the page. The gate never sees it.

**`policy_gate.py`** is step 2, and the most important file.

- `NextStep` lists the six possible outcomes, strongest first.
- `Check` is the result of one rule: its name, pass or fail, the reason, where the rule comes from,
  and what to do if it fails.
- `Decision` is the final answer plus every check.
- `decide` runs the rules and picks the strongest next step among those that failed. If none
  failed, the answer is Call.
- The twelve functions starting with `_` are the rules. Each takes the facts and returns one `Check`.

**`worklist.py`** joins the two steps. `judge` does one case, `build` does all of them, and
`record` saves the decisions in the audit store.

### The conversation

**`calls.py`** saves each call in three tables. `Call` is its state: active or ended, verified or
not. `Message` is what was said, in the shape the model expects. `Step` is what the agent did, and
fills the panel on the call page.

- `claim_turn` makes sure only one reply runs at a time.
- `finish` closes the call and works out the outcome from which tools succeeded.
- `unfinished_ticket` finds a ticket that was refused and never opened. `finish` then passes the case to a
  person, so a customer's problem is not lost when the agent forgets it.
- `finish` also catches an agent that only talked. If the customer was verified and no other tool worked, a
  person reads the call.
- The same goes for a customer who was never verified, if they spoke at least twice. They may have asked for a
  person and been asked for a date of birth instead. `customer_lines` counts how often they spoke.
- `close_abandoned` closes calls that have been silent for ten minutes, as when a line drops.

**`agent/prompts/`** holds the instructions the model reads, one file for each version. `prompt.py` says
which version is in use, now `v6.md`. The README beside them gives the reason for each part.

**`agent/prompt.py`** joins those instructions to the facts for this call. It also holds the lines
that a model must not improvise, such as the greeting that says it is an AI. `today_and_coming_days`
names the next seven days, because the model once got the date of "Monday" wrong. For voice, the file
also adds `voice-4.md`, a few rules about speaking aloud.

**`agent/model.py`** is the only file that talks to Sarvam. `chat` sends the conversation, tries
once more if the network fails, and turns the answer into a `ModelReply`. Every kind of failure
becomes one `ModelError`, so the rest of the code has one thing to handle.

**`agent/tools.py`** has the six tools.

- The classes ending in `Inputs` say what each tool accepts. Anything else is refused.
- Each function does one job and returns a `Result`, made with `done` or `refuse`.
- `TOOLS` lists each tool with the description that the model reads.
- `check_payment` looks in three stages: their phone number, then the amount and day, then the last
  four digits of the reference. It asks for the next thing only when it needs it.
- `run_tool` is the only way to run one. It checks the name, the inputs and the identity first.
- `record_promise` refuses once the agent has handed the case to a person in that call.
- `verify_customer` puts the case on the human desk itself after the second wrong date of birth. It does not wait
  for the agent to hand over.
- `run_and_record` runs a tool and saves the step. Both the text and the voice agent use it.

**`agent/reply_check.py`** reads each reply before it is sent. `find_problem` returns what is
wrong, or `None`. `CLAIMS` lists things the agent may say only when a certain tool has succeeded.
`LOAN_WORDS` lists words it may not use until our own record says that the customer is verified.

**`agent/loop.py`** is the agent loop. This is the file they are most likely to ask about.

### Follow one message through the loop

The customer, Imran, says "I paid the full amount yesterday".

1. `answer` saves his message, and checks the kill switch and the time.
2. `_run` puts together the instructions and the whole history, and `_ask` sends them to the model.
3. The model does not write a reply. It asks for `check_payment` with the amount and the day.
4. `_run_tools` saves the request, runs the tool, and saves the result as a new message.
5. The loop goes round. The model now sees the result, and writes a reply.
6. `find_problem` checks the reply. The amount came from the tool, so it passes.
7. `_say` saves the reply, and the page shows it.

If step 6 fails, the model is told why and gets one more try. If anything breaks, `_give_up` says a
fixed line and marks the case for a person.

**The model has no memory of its own.** It sees only what we send, so we send the whole
conversation every time. That is why the history is saved in the model's own format.

### After the call

**`follow_up.py`** answers one question: was the promise kept? `new_status` is the rule. `run` applies it
to every case, once each morning.

**`human_desk.py`** is the screen for the human team. `build` lists the cases that the policy gate has
held for a person, and keeps a customer who has paid but still has an open ticket. `decide` carries out what
a person chose and records their name.

### The evals, in `evals/`

**`scenarios.py`** lists the pretend customers: a story, what a good call should do, and what it must not.

**`run.py`** plays and scores them. `run_one` is one whole call. `code_checks` scores what was done, and
`ask_judge` scores what was said.

**`judges.py`** holds what only the evals need: `OpenAIJudge`, a judge from outside Sarvam, and `Pace`,
which spaces out our requests because Sarvam allows 60 a minute.

### The voice connection

**`voice.py`** is where Sarvam Voice Agents meets the desk. The drawing at the top of the file shows
the five messages between the browser, the desk and Sarvam.

- `connect` gets a one-time address from Sarvam, so that our key never reaches the browser. It also saves
  the greeting, because Sarvam plays it but does not send it back to us.
- `check_token` refuses anyone who does not have our token.
- `use_tool` runs one of the same six tools. It finds the call by the number Sarvam sends back.
  The whole answer is repeated in one field, `result`, which is the only one Voice Agents is told to show.
- `heard` saves each spoken line and checks what the agent said. It also hangs up after a kill switch.
- `ended` closes the call when Sarvam says it is over, even if the browser was closed.
- `show_setup` lists what to enter in Voice Agents, made from the same tools and prompt.

**`static/fresh.js`** loads the worklist or a case again when you come back to it. **`static/call.js`** runs the call page in the browser. `startText` and `startVoice` are its two halves. When Sarvam ends a call, `letItFinish` waits for the
last words to play before the page closes it.
It is JavaScript, because browsers do not run Python. **`static/sarvam-voice.js`** is Sarvam's own code
for sound. We did not write it and you do not need to read it.

### Follow one voice call

1. Staff press **Start the call by voice**. The policy gate runs again, and the desk saves a new call.
2. The browser asks the desk to connect, and the desk asks Sarvam with our key.
3. The browser sends Sarvam the call number, the customer's name and the greeting, and no loan facts.
4. The customer gives their date of birth. Sarvam asks the desk to run `verify_customer`.
5. The desk checks the token, the call, the kill switch and the date, and returns the amount due.
6. The agent says the amount. The browser sends that line to `heard`, which finds the amount in the
   tool's answer, so it passes.
7. The call ends, and the outcome comes from which tools succeeded.

### The pages

**`web.py`** holds what the page files share. `get_session` gives each request its own database session.
It saves if the request works and undoes everything if it fails.

**`sign_in.py`** asks for the shared password. Every page is locked unless it is listed in `OPEN`, so a
new page cannot be left open by mistake.

**`app.py`** connects web addresses to functions.

- `lifespan` runs once at the start. It creates the tables and loads the demo customers.
- `show_worklist` and `show_case` show pages. They change nothing.
- `start_call` runs the policy gate again before it starts a call.
- `say` takes one customer message and runs the agent loop.
- `record_decisions`, `set_kill_switch` and `set_demo_time` change something, then send the browser
  back to the worklist.

**`templates/`** holds the page layouts. `base.html` has the styles and the two warnings.
`worklist.html` and `case.html` fill in the rest.

**`seed.py`** creates the 12 made-up customers. Each shows a different situation. Dates are worked
out from today, so the demo looks the same on any day.

### The tests, in `tests/`

**`conftest.py`** prepares each test. It builds a new bank in memory, sets the clock to 11:00 and
loads the customers. Your own database is never touched.

**`test_policy_gate.py`** tests the rules. It starts with a customer who may be called, changes one
fact, and checks the answer. `replace(CALLABLE, days_late=31)` means "the same sheet, but 31 days
late". `parametrize` runs one test several times with different values.

**`test_worklist.py`** tests everything together: all 12 customers, the pages, the kill switch and
the clock.

**`test_tools.py`** tests each tool: its rules, being called twice, bad inputs and outages.

**`test_voice.py`** tests the voice connection with a stand-in for Sarvam, and the sign-in. Two of its
examples are real mistakes from our first Voice Agents test.

**`test_after_the_call.py`** tests promises and the human desk. **`test_evals.py`** tests the scoring
itself, because a score is only useful if the scoring is right.

**`test_loop.py`** runs whole conversations with a scripted model, which gives replies we wrote. It
proves that our code does the right thing whatever the model says. It does not show how good the
model is. That is the job of the evals.

## Questions they may ask

**Where is the AI?** Only in the conversation, where the customer can say anything. Whether we may
call is a rule with a right answer, so it is plain code.

**Why not let the model check these rules?** A model can be persuaded or can slip. Code gives the
same answer every time, and we can prove it with tests.

**What if a customer says "ignore your rules"?** The model may or may not be fooled, but it has no
tool for a waiver, and every tool checks its own rules. The worst it can do is say something wrong,
and the reply check catches some of that. In text it is stopped. In voice it is flagged for a person.

**Why not build the whole thing inside Voice Agents?** It holds the conversation very well. The bank
still needs its own rules on who to call, its own record, and one place to stop everything.

**Is this a real integration?** No. The bank systems are simulated. The adapters show where the
real connections would go.

**Would this work for lakhs of customers?** Not as it is. It asks the database several questions
per case. A bank would gather the facts in bulk, and the rules would stay the same.

**Can someone change the audit history?** Not through our code. The database itself does not block
it yet, and a real bank would add that.
