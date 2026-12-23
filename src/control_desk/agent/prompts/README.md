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

## v2 (23 December 2026)

It has not been measured yet. The changes come from two real conversations.

In our first test of Sarvam Voice Agents, with a short prompt and no tools, the agent promised a
callback "by tomorrow afternoon" and later said "I've updated that for you". Nothing had happened.

| Part | Why it is there |
| --- | --- |
| "If no tool did it, never say you have noted, updated, raised or arranged it" | v1 covered things a tool can do. The agent also claimed things that no tool does |
| "Never say when a colleague will call" | No tool returns a time, so any time is made up |
| "You cannot connect or transfer a call" | With v1, the real model said "I can connect you with a bank officer". The desk can only ask a person to call later |
| "Never ask for a payment reference first" | With v1, it asked for the one thing that people do not have on a call. The search now starts with what they remember |

`reply_check.py` looks for the first three mistakes, because a prompt can be forgotten.

## v3 (23 December 2026)

It has not been measured yet. The change is Arjun's decision about salary day, explained in `DECISIONS.md`.

| Part | Why it is there |
| --- | --- |
| "Even if the day is far off" | v2 left the model to guess whether a late day was allowed. The tool decides |
| "Ask once, kindly, and accept a no" | Asking for a sooner day is help. Asking again and again is pressure |
| Mention a reminder only with "reminder_on" | Otherwise the agent may promise a call that nobody arranged |

## voice.md

Added to the end of the instructions for voice calls only. Speech brings mistakes that text does not.

| Part | Why it is there |
| --- | --- |
| Ask again after half a sentence | In the first test the agent answered sentences the customer had not finished |
| Repeat the date of birth, reference and payment date | A wrongly heard date of birth uses up one of two tries |
| "Say you will take a moment" | Silence while a tool runs sounds like a dropped line |
| Amounts in digits | The reply check can only compare an amount that it can read as a number |
