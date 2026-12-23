# Prompt versions

Each version is one file. A call saves the version it used, so results can be compared. An old
version is never edited. A change means a new file and a new entry here.

## v1 (23 December 2026)

The first version. It has not been measured yet.

| Part | Why it is there |
| --- | --- |
| "A clear answer is a success, even if the customer cannot pay" | Without this, a model told to collect tends to keep asking for money |
| Reply in the customer's language | Many customers mix Hindi and English in one sentence |
| One or two short sentences | It will also be spoken aloud, and shorter replies cost less |
| Say only "about their account" until verified | A relative may answer. The code also withholds the loan facts, so there is nothing to leak |
| One line per situation, each naming a tool | The model chooses more reliably when each situation has one clear action |
| "Only after the tool returns ok" | Stops it saying a link was sent when it was not |
| Follow "do_next" when a tool refuses | The tool knows why it refused, so the advice belongs there and not in the prompt |
| The "Never" list | A first line of defence only. Tools and the reply check enforce what matters |
| Facts for this call come last | Everything before them is the same on every call, so it can be cached |
