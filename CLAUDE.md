# Collections control desk

A take-home project: early loan collections for a bank, with simulated systems. The owner is not a
programmer and has to explain every part, so clarity matters more than cleverness.

- Read `README.md`, `DECISIONS.md` and `docs/code-tour.md` before changing anything.
- Run `uv run ruff format .`, `uv run ruff check .` and `uv run pytest` before each commit.
- Comments say why, in plain English. Update the code tour and `DECISIONS.md` with each change.
- No AI decides who may be called. That is `policy_gate.py`, in plain Python.
- Rules that matter go inside the tools in `agent/tools.py`. A prompt is only the first line of defence.
- Never edit an old prompt version. Add a new file and an entry in `agent/prompts/README.md`.
- After changing a table, run `uv run python -m control_desk.seed`. It deletes the demo data.
- Secrets go in `.env`, which is never committed. Do not print them or put them in chat.
- Never describe the simulated bank systems as real, or something untested as working.
