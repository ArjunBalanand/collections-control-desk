# Collections control desk

Decides which overdue loan customers may be called, and shows why. It covers the time from just
before the due date to 30 days late.

Customers and bank systems are simulated. Nothing here calls anyone yet.

## Run it

You need [uv](https://docs.astral.sh/uv/).

```
uv sync
uv run uvicorn control_desk.app:app --reload
```

Open http://127.0.0.1:8000. The first start loads 12 made-up customers.

To start again with fresh data, stop the app and run `uv run python -m control_desk.seed`.
To run the tests, use `uv run pytest`.

## How it works

1. `facts.py` reads every bank system and fills one fact sheet for the case.
2. `policy_gate.py` checks ten rules against that sheet. It uses no AI and no database.
3. `worklist.py` does this for every case and can record the decisions in the audit store.
4. `app.py` shows the results.

The files in `systems/` are the simulated bank systems. Each has its own tables and an adapter
class. In a real deployment, the inside of the adapter would call the bank's API.

The numbers a bank would choose, such as calls per day, are in `bank_policy.py`.

## Not built yet

- The six tools, the text agent, and the voice agent on Sarvam Voice Agents
- Checking what the customer said against bank records after a call
- Following up promises, and the human desk
- Sign-in (needed before this goes on a public link)
- A run against Postgres. The code supports it, but only SQLite has been tested

See [DECISIONS.md](DECISIONS.md) for the reasons behind each choice, and the
[code tour](docs/code-tour.md) for an explanation of every file.
