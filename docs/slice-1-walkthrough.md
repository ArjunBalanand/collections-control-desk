# Slice 1 walkthrough

About 40 minutes. By the end you should be able to explain how the desk decides who to call.

## 1. Run it (5 minutes)

Follow "Run it" in the README. You can do slice 1 without a Sarvam key. If it is outside calling hours, set "Pretend it is" to 11:00.
You should see 3 customers marked Call.

## 2. Try it (10 minutes)

- Open **Priya Nair**. She is 9 days late but will not be called. Find the rule that stopped it.
- Set the time to 19:05. All 3 Call rows change to Wait. Priya's does not. Why?
- Set it back to 11:00, press **Stop all calling**, look at the list, then resume calling.
- Press **Record these decisions** and open any customer. The decision is now in the history.

## 3. Read the code in this order (15 minutes)

Keep the [code tour](code-tour.md) open beside it. It explains every file and the Python in it.

1. `bank_policy.py`: the numbers a bank would set.
2. `systems/payments.py`: one bank system. The class with `__tablename__` is the table. The class
   at the bottom is the adapter, the only way the rest of the code reaches it.
3. `facts.py`: `CaseFacts` is the fact sheet. `gather` fills it from the bank systems.
4. `policy_gate.py`: read `decide` first, then `_no_unmatched_payment` and `_within_hours`.
5. `tests/test_policy_gate.py`: each test changes one fact and checks the answer.

## 4. Make one change yourself (10 minutes)

The bank wants to keep cases for 45 days instead of 30.

1. Change the number in `bank_policy.py`.
2. Refresh the page. What happened to **Deepak Singh**, who is 43 days late?
3. Run `uv run pytest`. Three tests fail. Read what each one expected.
4. Decide whether the code or the tests are wrong now. Then change the number back to 30.

## 5. Check yourself

Answer these aloud, without looking:

1. Why does the gate not use AI?
2. Priya paid, yet the loan system says she is late. How does the desk know not to call?
3. What happens when a customer has no consent record, and why?
4. Which numbers come from RBI and which are ours?
5. What would change in the code if a real bank gave us its payments API?
