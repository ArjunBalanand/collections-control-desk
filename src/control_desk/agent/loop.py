"""The agent loop: one customer message in, one safe reply out.

    ask the model
      -> it wants a tool:  run the tool, add the result to the history, ask again
      -> it wants to talk: check the reply, then send it

The loop always ends, in one of four ways: a good reply, a reply that fails its check twice, a
model that does not answer, or too many steps. The last three hand the case to a person.

How to read this file:
- answer() is the front door. The web page calls it once for every message the customer sends.
- _run() is the loop itself.
- The other functions are small helpers. A name starting with "_" is only used inside this file.
"""

import time

from sqlalchemy.orm import Session

from ..bank_policy import BankPolicy
from ..calls import Call, CallStore
from ..systems.outage import MODEL, SystemDown, require_up
from ..systems.settings import DeskSettings
from . import prompt
from .model import MODEL_NAME, Model, ModelError, ModelReply
from .reply_check import find_problem
from .tools import TOOLS, Context, run_and_record

# The most times we ask the model about one customer message. Without a limit, a model that kept
# asking for tools would never stop.
MAX_MODEL_CALLS = 6

# The model needs a description of each tool: its name, what it does and what inputs it takes.
# We build that list once, when the app starts, and send the same list every time.
TOOLS_FOR_MODEL = []
for tool in TOOLS:
    TOOLS_FOR_MODEL.append(tool.for_model())


def answer(session: Session, call: Call, text: str, model: Model, policy: BankPolicy) -> None:
    """Handle one customer message. The reply and every step are saved as they happen.

    text is what the customer typed, for example "I already paid this."
    It returns nothing: everything it does is saved in the database, and the page reads it there.
    """
    # The call record book: it reads and writes this call's messages and steps.
    store = CallStore(session)
    # Write the customer's message down first. "user" means the customer.
    store.add_message(call, {"role": "user", "content": text})
    # Each commit makes the latest step visible to the page, which is asking for updates.
    session.commit()

    # try:     do the normal work.
    # except:  if the model or a bank system fails anywhere inside, jump here instead.
    # finally: whatever happened, always run this last part.
    try:
        # The kill switch and closing time apply in mid-call too, not only before it.
        # must_stop gives back a reason to stop, or None if the call may go on.
        stop_reason = must_stop(session, policy)
        if stop_reason is not None:
            store.add_step(
                call, kind="guardrail", name="call stopped", ok=False, summary=stop_reason
            )
            # Say goodbye with a line we wrote ourselves, not one from the model.
            goodbye = prompt.fixed_line(prompt.CLOSING_LINES, call.language)
            _say(store, call, goodbye)
            store.finish(call)
            return

        _run(session, store, call, model, policy)

    except (ModelError, SystemDown) as problem:
        # The model failed, or a system is down. Say a safe fixed line and pass the case to a person.
        _give_up(store, call, str(problem))

    finally:
        # working_since marks the call as busy, so a second press of Send waits its turn.
        # It is cleared in "finally", so a failure can never leave the call stuck as busy.
        call.working_since = None
        session.commit()


def _run(session, store, call, model, policy) -> None:
    """The loop: ask the model, run any tools it asks for, and send its reply once it is safe."""
    # The first saved message is always the greeting the agent opened the call with.
    greeting = store.messages(call)[0]["content"]
    # The instructions for the model, with this customer's name, language and today's date.
    # The loan amount is not in here: the model only gets it from the verify tool.
    today = DeskSettings(session).now().date()
    system = prompt.system_message(call.customer_name, call.language, today, greeting)
    # Everything the tools need: the database, this call and the bank's limits.
    ctx = Context(session, call, policy)
    # If a reply is blocked, we tell the model why, once. "correction" holds that note.
    correction = []
    already_corrected = False

    # THE LOOP. Go round at most MAX_MODEL_CALLS times. Each round is one question to the model.
    for round_number in range(MAX_MODEL_CALLS):
        # The model has no memory of its own, so every round we send it everything: the
        # instructions, the whole conversation so far, and any correction.
        # [1:] skips the first message, the greeting, because it is already in the instructions.
        history = store.messages(call)[1:]
        messages_to_send = [system] + history + correction
        reply = _ask(session, store, call, model, messages_to_send)
        # A correction is used once only.
        correction = []

        # Did the model ask for a tool instead of talking?
        if reply.tool_calls:
            # Our code runs the tool, not the model. The result goes into the history.
            _run_tools(session, store, ctx, reply)
            # Go back to the top of the loop and ask again. The model will see the result.
            continue

        # The model wrote a reply. Check it before the customer sees it.
        # problem stays None if the reply is fine. Otherwise it says what is wrong.
        if reply.cut_off:
            problem = "The reply was cut off"
        else:
            # tools_done lists every tool that really succeeded on this call, so the check can
            # catch a reply that claims something was done when it was not. call.verified lets it
            # stop any talk of the loan before the date of birth has been checked.
            problem = find_problem(reply.text, history, store.tools_done(call), call.verified)

        if problem is None:
            # The good ending: send the reply and stop the loop.
            _say(store, call, reply.text)
            return

        # The reply broke a rule. Record it for staff, but never send it to the customer.
        store.add_step(
            call,
            kind="guardrail",
            name="reply stopped",
            ok=False,
            summary=problem,
            detail={"blocked_reply": reply.text},
        )
        session.commit()

        # A second bad reply in a row: give up. answer() then hands the case to a person.
        if already_corrected:
            raise ModelError("Two replies in a row failed the check")
        already_corrected = True

        # First bad reply: show the model its mistake and let it try once more.
        # This note is not saved, so it never clutters the history.
        if reply.text:
            blocked_text = reply.text
        else:
            blocked_text = "(empty)"
        note = (
            "[Message from the bank's system, not the customer] Your last reply was not sent. "
            f"{problem}. Write it again without that."
        )
        correction = [
            {"role": "assistant", "content": blocked_text},
            {"role": "user", "content": note},
        ]

    # We only get here if every round ran out without a good reply.
    raise ModelError(f"No reply after {MAX_MODEL_CALLS} steps")


def _ask(session, store, call, model, messages) -> ModelReply:
    """Send the messages to the model, record the step, and give back its reply."""
    # Note the time, so we can record how long the model took.
    started = time.monotonic()
    try:
        require_up(session, MODEL)  # lets the demo pretend that the model is down
        reply = model.chat(messages, TOOLS_FOR_MODEL, call.id)
    except (ModelError, SystemDown) as problem:
        # Record the failed step, then pass the problem on with "raise", so answer() catches it.
        store.add_step(
            call,
            kind="model",
            name=MODEL_NAME,
            ok=False,
            summary=str(problem),
            milliseconds=_since(started),
        )
        raise

    # Describe what the model wanted, for the panel on the call page.
    tool_names = []
    for tool_call in reply.tool_calls:
        tool_names.append(tool_call.name)
    if tool_names:
        summary = "Asked for " + ", ".join(tool_names)
    else:
        summary = "Wrote a reply"

    # Record the step: what it did, the tokens (pieces of text) it used, the time and the cost.
    store.add_step(
        call,
        kind="model",
        name=MODEL_NAME,
        ok=True,
        summary=summary,
        detail={
            "tokens_in": reply.tokens_in,
            "tokens_cached": reply.tokens_cached,
            "tokens_out": reply.tokens_out,
        },
        milliseconds=_since(started),
        rupees=reply.rupees,
    )
    session.commit()
    return reply


def _run_tools(session, store, ctx: Context, reply: ModelReply) -> None:
    """Run every tool the model asked for, and save each request and its result."""
    # The model's request goes in the history first. Each result must follow the request it
    # answers, because that is the order the model expects to read them in.
    requests = []
    for wanted in reply.tool_calls:
        requests.append(
            {
                "id": wanted.id,
                "type": "function",
                "function": {"name": wanted.name, "arguments": wanted.arguments},
            }
        )
    # Any words that came with the request are left out. They have not been through the reply check,
    # and the model speaks again once it has seen the result.
    store.add_message(ctx.call, {"role": "assistant", "content": "", "tool_calls": requests})

    for wanted in reply.tool_calls:
        # THE LINE THAT RUNS A TOOL. It checks the rules, runs the tool and records the step.
        # The voice agent uses the same function, so both follow the same rules.
        result = run_and_record(ctx, wanted.name, wanted.arguments)
        # Put the result in the history, so the model reads it next round. tool_call_id ties
        # this result to the request it answers.
        store.add_message(
            ctx.call, {"role": "tool", "tool_call_id": wanted.id, "content": result.as_json()}
        )
        # What the tool changed and the record of it are saved together, or not at all.
        session.commit()


def must_stop(session: Session, policy: BankPolicy) -> str | None:
    """Why a call that is under way must end now, or None. Voice calls use this too."""
    settings = DeskSettings(session)
    if settings.calling_paused:
        return "The kill switch was turned on during the call"

    # A call may go on from 08:00 until just before 19:00.
    now = settings.now().time()
    after_opening = now >= policy.contact_opens
    before_closing = now < policy.contact_closes
    if not (after_opening and before_closing):
        return "Contact hours ended during the call"

    return None


def _give_up(store: CallStore, call: Call, problem: str) -> None:
    """Say something safe and make sure a person picks the case up."""
    # Mark the case for a person. If it is already marked, keep the first reason.
    if not call.needs_person:
        call.needs_person = f"The agent could not continue. {problem}"
    store.add_step(call, kind="guardrail", name="handed to a person", ok=False, summary=problem)
    # A fixed line we wrote ourselves, in the customer's language. The model is not trusted here.
    safe_line = prompt.fixed_line(prompt.SAFE_LINES, call.language)
    _say(store, call, safe_line)


def _say(store: CallStore, call: Call, text: str) -> None:
    """Send a line to the customer, by saving it as the agent's message."""
    store.add_message(call, {"role": "assistant", "content": text})


def _since(started: float) -> int:
    """How many milliseconds have passed since 'started'."""
    seconds = time.monotonic() - started
    return int(seconds * 1000)
