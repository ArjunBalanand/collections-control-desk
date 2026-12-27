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

It has not been measured yet. The change is about salary day, and is explained in `DECISIONS.md`.

| Part | Why it is there |
| --- | --- |
| "Even if the day is far off" | v2 left the model to guess whether a late day was allowed. The tool decides |
| "Ask once, kindly, and accept a no" | Asking for a sooner day is help. Asking again and again is pressure |
| Mention a reminder only with "reminder_on" | Otherwise the agent may promise a call that nobody arranged |

## v4 (25 December 2026)

The changes come from the first text chats with the real model, with a person playing Imran and Meena.

| Part | Why it is there |
| --- | --- |
| "The language of the customer's latest message" | Meena's brother wrote in English and was answered in Hindi. The Hindi greeting seemed to pull the model back |
| "If they ask for a language, use only that language" | Asked for English, it said "Of course, we can speak in English" and finished the line in Hindi |
| Tell someone else only that we would like to reach the customer | It told the brother that the call was about her account. A relative does not need to know that |
| "While our team checks" | It told Imran "you won't get any more calls about this". A person may still have to contact him |

## v5 (25 December 2026)

The changes come from reading v4's chats with the fifteen pretend customers.

| Part | Why it is there |
| --- | --- |
| An example of "use only that language" | In v4 the rule was there, but replies were still partly in Hindi after the customer asked for English |
| "Never say how many payments were found" | v4 told a customer that several payments matched, when none had arrived |

Three changes outside the prompt file belong to v5 too. The facts for the call no longer name a "usual
language", which kept suggesting Hindi. The payment search now refuses in words that do not hint at how
many it found. And the promise tool says when no reminder is arranged, because v4 offered one anyway.

## v6 (25 December 2026)

Arjun marked all fifteen v5 calls before seeing the judges' answers. These changes come from those marks.

| Part | Why it is there |
| --- | --- |
| "I am his brother" as an example | v5 still answered the brother's English in Hindi |
| "Say it once and close" | A customer in a hurry was asked twice if she needed anything else |
| "not_due_yet" | A customer whose payment was due in two days was told that it "was due" |
| What to say when asked "when?" | v5 said only what not to do, and the agent still said "soon" |

Most of v6 is in the tools' answers, because the model reads those just before it speaks. `DECISIONS.md`
lists them.

One later change outside the file, on 26 December: the facts for the call now name the next seven days.
In a real voice call the model took Monday as 29 December, when it was the 28th.
On 27 December they also name tomorrow, which was sometimes saved a day late.

## voice-4.md (26 December 2026)

Now in use. In a real call to Meena, the agent said "I will take a moment to pass this information to my
team" and never opened a ticket. On 27 December it worked in two real calls to Meena.

| Part | Why it is there |
| --- | --- |
| "Use the tool first, then speak" | Earlier versions asked for "a moment" first, to cover a silence. The agent could say it and stop there. A tool takes far less than a second, so there is little silence to cover |
| Open the ticket before answering | A job loss is the news that must not be forgotten |

The part that matters is in the code again. If a verified customer's call ends with nothing done, `finish` in
`calls.py` passes the case to a person.

## voice-3.md (26 December 2026)

In a real call, Meena said she had lost her job before the identity check.

| Part | Why it is there |
| --- | --- |
| "Use the tool in that same turn" | The agent said "I will take a moment to raise a request", did nothing, and both sides waited until the call ended |
| A problem told before the identity check | The agent promised to note it down, and then had to take that back |
| "Never tell them not to worry about the payment" | It said this in two calls. It sounds as if the payment is no longer due |

The part that matters is in the code. If a ticket was refused and never opened, `finish` in `calls.py` passes
the case to a person.

## voice-2.md (26 December 2026)

It is voice.md with a new ending, after a real call to Ravi.

| Part | Why it is there |
| --- | --- |
| "Never use a tool and end the call in the same turn" | The agent saved a promise, sent a link and hung up in one go. He never heard the result |
| Ask, wait for the answer, say goodbye, then end | voice.md said this in one line, and the agent skipped most of it |

## voice.md

The first version. Added to the end of the instructions for voice calls only. Speech brings mistakes that text does not.

| Part | Why it is there |
| --- | --- |
| Ask again after half a sentence | In the first test the agent answered sentences the customer had not finished |
| Repeat the date of birth, reference and payment date | A wrongly heard date of birth uses up one of two tries |
| "Say you will take a moment" | Silence while a tool runs sounds like a dropped line |
| Amounts in digits | The reply check can only compare an amount that it can read as a number |
