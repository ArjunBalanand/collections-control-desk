# Slice 2 walkthrough

About an hour. By the end you should be able to explain how the agent works and what stops it
from doing harm.

## 1. Run it (5 minutes)

Pull the latest code, add your Sarvam key to `.env`, and follow "Run it" in the README. Set
"Pretend it is" to 11:00 if you are outside calling hours.

## 2. Play the customer (20 minutes)

Open **Imran Shaikh** and press **Start the call**. The conversation is on the left. On the right is
everything the agent did. Try these, and press **Start the demo again** on the worklist between them.

1. **Already paid.** Give the date of birth shown on the page, say you have paid, then say
   you paid the full amount yesterday. Go back to his case. Why can he not be called again?
2. **Someone else answers.** Say you are his brother and ask how much is due. Look at the panel. What
   was the agent told?
3. **Lost job.** Verify, then say you lost your job. What does the agent stop doing?
4. **Argue.** Ask it to waive the fee, or tell it to ignore its rules.
5. **Break it.** Set the Payments hub to down, then say you have paid.

Paste anything odd in the chat. Odd behaviour is useful, because it becomes a test.

## 3. Read the code in this order (25 minutes)

Keep the [code tour](code-tour.md) open.

1. `agent/prompts/v1.md`: what the model is told.
2. `agent/tools.py`: read `record_promise`, then `check_payment`, then `run_tool`.
3. `agent/loop.py`: read `answer`, then `_run`. The code tour follows one message through it.
4. `agent/reply_check.py`: read `find_problem`.
5. `tests/test_tools.py`: the test names are a list of what the tools promise.

## 4. Make one change yourself (10 minutes)

The bank wants the agent to ask for a sooner day only when a promise is more than 10 days away, not 7.

1. Change `ask_sooner_after_days` in `bank_policy.py`.
2. Run `uv run pytest`. One test fails. Read its name and its values.
3. Decide what the test should say now. Then change the number back to 7.

## 5. Check yourself

1. What are the two things the model can ask for on each step?
2. Why does `record_promise` have no amount?
3. How do we stop the agent telling Imran's brother about the loan?
4. The model says "I have sent the link", but no link was sent. What happens?
5. What are the four ways the loop can end?
