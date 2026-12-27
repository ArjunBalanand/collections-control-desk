# Collections control desk

Decides which overdue loan customers may be called, holds the conversation, and records what was
done. It covers the time from just before the due date to 30 days late.

Customers and bank systems are simulated. You play the customer, in text or by voice in the browser.
Nobody is phoned.

## Run it

You need [uv](https://docs.astral.sh/uv/) and a Sarvam API key. Copy `.env.example` to `.env` and put
your key in it.

```
uv sync
uv run python -m control_desk.seed
uv run uvicorn control_desk.app:app --reload
```

Open http://127.0.0.1:8000. The second command loads 12 made-up customers. Run it again after you
pull a new version, because it also brings the tables up to date.

If it is outside 08:00 to 19:00 in India, nobody may be called. Set "Pretend it is" to 11:00.
To run the tests, use `uv run pytest`. To run them on Postgres too, set `TEST_DATABASE_URL` to an
**empty** database. The tests delete what is in it.

## Put it online

Voice calls need a public link, because Sarvam must be able to reach the tools.

1. On Render, choose **New**, then **Blueprint**, and pick this repository. It reads `render.yaml`.
2. Enter a password for `DEMO_PASSWORD` and your `SARVAM_API_KEY`. Leave the voice values for now.
3. Open the link, sign in, and open **Voice agent set-up** at the bottom of the worklist. It lists
   everything to enter in Sarvam Voice Agents.
4. Add the four voice values on Render. The voice button then appears on each case.

## How it works

1. `facts.py` reads every bank system and fills one fact sheet for the case.
2. `policy_gate.py` checks twelve rules against that sheet. It uses no AI and no database.
3. `worklist.py` does this for every case and can record the decisions in the audit store.
4. `agent/loop.py` runs the conversation. The model asks for tools, and our code runs them.
5. `agent/tools.py` holds the six tools. Each checks its own rules.
6. `agent/reply_check.py` reads every reply before the customer sees it.
7. `follow_up.py` checks each morning whether promises were kept.
8. `human_desk.py` lists what needs a person and saves what they decide, with their name.
9. `evals/` plays pretend customers against the agent and scores each call.
10. `voice.py` connects Sarvam Voice Agents to the same tools and rules.
11. `calls.py` saves the conversation and every step.
12. `app.py` shows the pages.

## Score the agent

```
uv run python -m control_desk.evals.run
```

This needs your Sarvam key. With an OpenAI key as well, GPT is the main judge. Fifteen pretend customers
talk to the agent, which takes about five minutes. On the Evals page, read each call and mark it yourself.
Then the page shows what the judges said.

## See it fail safely

On a call, choose a system under "Pretend this is down", or press **Drop the line**. The policy
gate refuses new calls when it cannot read a bank system. In mid-call, the agent says it cannot
check and passes the case to a person.

The files in `systems/` are the simulated bank systems. Each has its own tables and an adapter
class. In a real deployment, the inside of the adapter would call the bank's API.

The numbers a bank would choose, such as calls per day, are in `bank_policy.py`.

## Not built yet

- Calls over a phone line. On 26 December 2026 all six tools worked in real voice calls in the browser, but
  that was only a handful of calls with one tester
- The message from Sarvam when a voice call ends. The desk can receive it, but it is not switched on in Voice
  Agents. Until then, if the customer closes the browser, the desk ends the call after ten silent minutes
- Evals on real recorded calls. Fifteen pretend customers were run three times, in text. The agent took the right
  action in all 45 calls. On the stricter check, which includes its wording, it passed 9, then 7, then 11 after we
  gave it an exact sentence for handovers. Scores vary between runs, so this is encouraging but not proof. What
  still goes wrong is in `DECISIONS.md`

See [DECISIONS.md](DECISIONS.md) for the reasons behind each choice, and the
[code tour](docs/code-tour.md) for an explanation of every file.
