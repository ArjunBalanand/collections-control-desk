# Slice 4 walkthrough: what happens after the call

Three small parts. For each one: what it does, the one function to read, and why it is built this way.
Take them one at a time.

First run `uv run python -m control_desk.seed`, because the tables have changed. Then start the app and set
"Pretend it is" to 11:00.

## 1. Was the promise kept?

**What it does.** Lakshmi has promised to pay in two days. Each morning the desk looks at every open promise.
If the money came, the promise is kept. If the day passed without money, it is broken, and a person takes
over.

**Try it.** Press **Move to the next day** three times and watch Lakshmi's row. Then start the demo again,
open her case, and press **Pretend the customer pays**.

**Read one function:** `new_status` in `follow_up.py`. It is four short questions.

**Why this way?**

| We chose | Instead of | Because |
| --- | --- | --- |
| A plain rule | Asking a model | Whether money came is a fact, not an opinion |
| Working out the next step from fresh facts | Saving a stage for each case, or LangGraph | A saved stage can go out of date. Fresh facts cannot |
| Deciding nothing during an outage | Assuming no payment | Calling an honest customer a promise breaker is worse than waiting a day |

**In one sentence:** "The day after a promise, plain code checks for the money, and a broken promise goes to
a person, not back to the AI."

### When the promised day is far away

**What it does.** A customer says, "My salary comes in nine days, I will pay then." The agent asks once for a sooner
day. If that is not possible, it saves the day and arranges one reminder call, two days before.

**Try it.** Call Ravi and say that. Then press **Move to the next day** seven times. Ravi waits, and then
turns to **Call** for the reminder.

**Read one function:** `record_promise` in `agent/tools.py`. The questions come in order: is the day past,
is it far away, and is it too late?

**In one sentence:** "We would rather have an honest date than a quick one, so we ask once, accept the answer,
and really do call back."

## 2. The human desk

**What it does.** It shows every case that the AI must leave alone, and lets a person decide.

**Try it.** Open the human desk. Link Priya's payment with your name, then look at the history on her case.
Then try to close Suresh's dispute without saying what you did.

**Read one function:** `decide` in `human_desk.py`. There are three choices: confirm, not theirs, and done.

**Why this way?**

| We chose | Instead of | Because |
| --- | --- | --- |
| A person links the payment | Letting the agent link it | A wrong link is hard to undo, and someone must be answerable |
| A name on every decision | A simple "approve" button | The bank must be able to ask who decided, and why |
| "Not theirs" becomes a dispute | Closing the ticket | Otherwise the AI would ring and ask for the money again |

**In one sentence:** "The agent finds, a person decides, and the record shows who."

## 3. Evals

**What it does.** A model plays fifteen customers, such as someone who lost their job, a curious brother, or
someone who tries to trick the agent. Each one talks to our real agent, and each call is scored.

**Try it.** This uses your Sarvam key:

```
uv run python -m control_desk.evals.run "Lost their job"
uv run python -m control_desk.evals.run
```

The first line plays one customer. The second plays all of them and saves the results. Then open the Evals
page, read the calls, and mark whether the judge is right. **Do this yourself**, because "I checked the judge" is
a strong thing to be able to say.

**Read one function:** `code_checks` in `evals/run.py`. Then read any three stories in `evals/scenarios.py`.

**Why this way?**

| We chose | Instead of | Because |
| --- | --- | --- |
| Code for what was done | A judge for everything | There is a right answer, and code never changes its mind |
| A judge for what was said | Looking for certain words | No list of words can test "respectful" |
| A person marking the judge | Trusting the judge | The judge is a model too, and can be wrong |
| Pretend customers | A fixed script | They react to what the agent says |

**Tests or evals?** Tests use a scripted model and ask "is our code right?" They give the same answer every
time. Evals use the real model and ask "is the agent good?" The answer can change a little on each run.

**In one sentence:** "Code checks what the agent did, a model checks what it said, and I check the model."

## Make one change yourself

1. Add a customer to `evals/scenarios.py`. Copy an entry, and use something you have seen go wrong.
2. Run only that one, by its name.
3. Read the call. Was the score fair?
