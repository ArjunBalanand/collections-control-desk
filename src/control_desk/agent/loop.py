"""The agent loop: one customer message in, one safe reply out.

    ask the model
      -> it wants a tool:  run the tool, add the result to the history, ask again
      -> it wants to talk: check the reply, then send it

The loop always ends, in one of four ways: a good reply, a reply that fails its check twice, a
model that does not answer, or too many steps. The last three hand the case to a person.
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
from .tools import TOOLS, Context, run_tool

MAX_MODEL_CALLS = 6  # for one customer message
TOOLS_FOR_MODEL = [tool.for_model() for tool in TOOLS]


def answer(session: Session, call: Call, text: str, model: Model, policy: BankPolicy) -> None:
    """Handle one customer message. The reply and every step are saved as they happen."""
    store = CallStore(session)
    store.add_message(call, {"role": "user", "content": text})
    # Each commit makes the latest step visible to the page, which is asking for updates.
    session.commit()

    try:
        # The kill switch and closing time apply in mid-call too, not only before it.
        if reason := _must_stop(session, policy):
            store.add_step(call, "guardrail", "call stopped", False, reason)
            _say(store, call, prompt.fixed_line(prompt.CLOSING_LINES, call.language))
            store.finish(call)
            return
        _run(session, store, call, model, policy)
    except (ModelError, SystemDown) as problem:
        _give_up(store, call, str(problem))
    finally:
        call.working_since = None
        session.commit()


def _run(session, store, call, model, policy) -> None:
    greeting = store.messages(call)[0]["content"]
    today = DeskSettings(session).now().date()
    system = prompt.system_message(call.customer_name, call.language, today, greeting)
    ctx = Context(session, call, policy)
    correction: list[dict] = []
    already_corrected = False

    for _ in range(MAX_MODEL_CALLS):
        # The history starts with our greeting. That line is already in the system message, so it
        # is skipped here and the first message after the instructions is the customer's.
        history = store.messages(call)[1:]
        reply = _ask(session, store, call, model, [system, *history, *correction])
        correction = []

        if reply.tool_calls:
            _run_tools(session, store, ctx, reply)
            continue

        link_sent = any(s.name == "send_payment_link" and s.ok for s in store.steps(call))
        problem = "The reply was cut off" if reply.cut_off else None
        problem = problem or find_problem(reply.text, history, link_sent)
        if problem is None:
            _say(store, call, reply.text)
            return

        store.add_step(
            call, "guardrail", "reply stopped", False, problem, {"blocked_reply": reply.text}
        )
        session.commit()
        if already_corrected:
            raise ModelError("Two replies in a row failed the check")
        already_corrected = True
        # Show the model its mistake once. This is not saved, so it never clutters the history.
        correction = [
            {"role": "assistant", "content": reply.text or "(empty)"},
            {
                "role": "user",
                "content": f"[Message from the bank's system, not the customer] Your last reply "
                f"was not sent. {problem}. Write it again without that.",
            },
        ]
    raise ModelError(f"No reply after {MAX_MODEL_CALLS} steps")


def _ask(session, store, call, model, messages) -> ModelReply:
    started = time.monotonic()
    try:
        require_up(session, MODEL)  # lets the demo pretend that the model is down
        reply = model.chat(messages, TOOLS_FOR_MODEL, call.id)
    except (ModelError, SystemDown) as problem:
        store.add_step(call, "model", MODEL_NAME, False, str(problem), milliseconds=_since(started))
        raise
    wants = ", ".join(tool_call.name for tool_call in reply.tool_calls)
    store.add_step(
        call,
        "model",
        MODEL_NAME,
        True,
        f"Asked for {wants}" if wants else "Wrote a reply",
        {
            "tokens_in": reply.tokens_in,
            "tokens_cached": reply.tokens_cached,
            "tokens_out": reply.tokens_out,
        },
        _since(started),
        reply.rupees,
    )
    session.commit()
    return reply


def _run_tools(session, store, ctx: Context, reply: ModelReply) -> None:
    # The model's request goes in the history first. Each result must follow the request it answers.
    store.add_message(
        ctx.call,
        {
            "role": "assistant",
            "content": reply.text,
            "tool_calls": [
                {
                    "id": wanted.id,
                    "type": "function",
                    "function": {"name": wanted.name, "arguments": wanted.arguments},
                }
                for wanted in reply.tool_calls
            ],
        },
    )
    for wanted in reply.tool_calls:
        started = time.monotonic()
        result = run_tool(ctx, wanted.name, wanted.arguments)
        store.add_step(
            ctx.call,
            "tool",
            wanted.name,
            result.ok,
            result.summary,
            {"inputs": wanted.arguments, "result": result.data},
            _since(started),
        )
        store.add_message(
            ctx.call, {"role": "tool", "tool_call_id": wanted.id, "content": result.as_json()}
        )
        # What the tool changed and the record of it are saved together, or not at all.
        session.commit()


def _must_stop(session: Session, policy: BankPolicy) -> str | None:
    settings = DeskSettings(session)
    if settings.calling_paused:
        return "The kill switch was turned on during the call"
    if not policy.contact_opens <= settings.now().time() < policy.contact_closes:
        return "Contact hours ended during the call"
    return None


def _give_up(store: CallStore, call: Call, problem: str) -> None:
    """Say something safe and make sure a person picks the case up."""
    call.needs_person = call.needs_person or f"The agent could not continue. {problem}"
    store.add_step(call, "guardrail", "handed to a person", False, problem)
    _say(store, call, prompt.fixed_line(prompt.SAFE_LINES, call.language))


def _say(store: CallStore, call: Call, text: str) -> None:
    store.add_message(call, {"role": "assistant", "content": text})


def _since(started: float) -> int:
    return int((time.monotonic() - started) * 1000)
