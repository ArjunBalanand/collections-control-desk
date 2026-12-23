# Slice 3 walkthrough

About 40 minutes. By the end you should be able to explain how a voice platform is connected to a
bank's systems safely.

## 1. Run it (5 minutes)

```
uv sync
uv run python -m control_desk.seed
uv run uvicorn control_desk.app:app --reload
```

The second command is needed this time, because the call table has two new columns. Voice appears only
after the desk is online and Voice Agents is set up. Everything else works on your laptop.

## 2. Read the code in this order (25 minutes)

1. `voice.py`: the drawing at the top, then `use_tool`, then `heard`.
2. `agent/reply_check.py`: `CLAIMS`. Find the row that catches "I've updated that for you".
3. `agent/prompts/README.md`: the v2 entry, which says what went wrong and what changed.
4. `tests/test_voice.py`: read the test names as a list of promises.
5. "Follow one voice call" in the [code tour](code-tour.md).

## 3. Make one change yourself (10 minutes)

1. Open `tests/test_voice.py` and find `test_a_claim_needs_its_tool`.
2. Add a line with a false claim of your own, such as `("I have cancelled the fee.", None),`.
3. Run `uv run pytest`. Your test fails, because no row in `CLAIMS` knows the word "cancelled".
4. Add `cancelled` beside `arranged` in `reply_check.py`, and run the tests again.

This is how the desk improves: a mistake becomes a test, and then the test is made to pass.

## 4. Check yourself

1. Why does the browser never get the Sarvam key?
2. How does a tool know which customer it is working for? Could the model change that?
3. The agent says a wrong amount. What happens in text? What happens in voice?
4. Why does a refused tool return a normal answer and not an error?
5. What happens if the customer closes the browser in mid-call?
