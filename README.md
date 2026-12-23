# Collections control desk

Decides which overdue loan customers may be called, holds the conversation, and records what was
done. It covers the time from just before the due date to 30 days late.

Customers and bank systems are simulated. The conversation is in text for now, and you play the
customer. Nobody is phoned.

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
To run the tests, use `uv run pytest`.

## How it works

1. `facts.py` reads every bank system and fills one fact sheet for the case.
2. `policy_gate.py` checks twelve rules against that sheet. It uses no AI and no database.
3. `worklist.py` does this for every case and can record the decisions in the audit store.
4. `agent/loop.py` runs the conversation. The model asks for tools, and our code runs them.
5. `agent/tools.py` holds the six tools. Each checks its own rules.
6. `agent/reply_check.py` reads every reply before the customer sees it.
7. `calls.py` saves the conversation and every step.
8. `app.py` shows the pages.

## See it fail safely

On a call, choose a system under "Pretend this is down", or press **Drop the line**. The policy
gate refuses new calls when it cannot read a bank system. In mid-call, the agent says it cannot
check and passes the case to a person.

The files in `systems/` are the simulated bank systems. Each has its own tables and an adapter
class. In a real deployment, the inside of the adapter would call the bank's API.

The numbers a bank would choose, such as calls per day, are in `bank_policy.py`.

## Not built yet

- The voice agent, on Sarvam Voice Agents and the same tools
- Following up promises and payments, and the human desk page
- Evals with simulated borrowers
- Sign-in (needed before this goes on a public link)
- A run against Postgres. The code supports it, but only SQLite has been tested

See [DECISIONS.md](DECISIONS.md) for the reasons behind each choice, and the
[code tour](docs/code-tour.md) for an explanation of every file.
