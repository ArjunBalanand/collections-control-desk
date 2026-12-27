"""The desk's own record of each call: its state, its messages, and every step taken.

Three kinds of state are kept apart on purpose:
- This file holds one conversation: what was said, and whether the person is verified.
- The collections system holds the case, which lives for days: attempts and promises.
- The audit store holds history, which is only ever added to.

All of it is in the database and none in memory, so a restart in mid-call loses nothing.
"""

from datetime import datetime, timedelta
from uuid import uuid4

from sqlalchemy import JSON, ForeignKey, select, update
from sqlalchemy.orm import Mapped, Session, mapped_column

from .db import Base
from .systems.audit import AuditStore
from .systems.collections import CollectionsSystem
from .systems.settings import DeskSettings

ABANDONED_AFTER = timedelta(minutes=10)
TURN_CANNOT_TAKE_LONGER_THAN = timedelta(minutes=3)

# What a successful tool says about the call. The first match wins, so the most important is first.
OUTCOMES = [
    ("open_ticket", "ticket opened"),
    ("check_payment", "payment being matched"),
    ("hand_to_human", "handed to a person"),
    ("record_promise", "promise to pay"),
    ("send_payment_link", "payment link sent"),
]


# One row per call.
class Call(Base):
    __tablename__ = "desk_call"
    id: Mapped[str] = mapped_column(primary_key=True)
    case_id: Mapped[str]
    channel: Mapped[str]  # text (our own agent) or voice (Sarvam Voice Agents)
    attempt_id: Mapped[int]
    # Copied when the call starts, so the conversation can go on if the CRM stops answering.
    customer_name: Mapped[str]
    language: Mapped[str]
    prompt_version: Mapped[str]
    started_at: Mapped[datetime]
    status: Mapped[str] = mapped_column(default="active")  # active, ended or dropped
    outcome: Mapped[str | None]
    # Set by the verify tool and by nothing else. The model cannot write to this.
    verified: Mapped[bool] = mapped_column(default=False)
    identity_tries: Mapped[int] = mapped_column(default=0)
    wrong_person: Mapped[bool] = mapped_column(default=False)
    # How many lines the agent had spoken when the promise tool told it to ask for a sooner day.
    # Empty means it was never told to.
    told_to_ask_sooner: Mapped[int | None]
    # Why a person must take over. Empty means no person is needed.
    needs_person: Mapped[str | None]
    sarvam_id: Mapped[str | None]  # Sarvam's own reference for a voice call
    last_active: Mapped[datetime]  # real time, not the demo clock
    working_since: Mapped[datetime | None]  # set while the agent is preparing a reply


# One row per message, in the shape the model expects, so the history can be sent back as it is.
class Message(Base):
    __tablename__ = "desk_message"
    id: Mapped[int] = mapped_column(primary_key=True)
    call_id: Mapped[str] = mapped_column(ForeignKey("desk_call.id"))
    body: Mapped[dict] = mapped_column(JSON)


# One row per thing the agent did. This is the trace shown beside the conversation.
class Step(Base):
    __tablename__ = "desk_step"
    id: Mapped[int] = mapped_column(primary_key=True)
    call_id: Mapped[str] = mapped_column(ForeignKey("desk_call.id"))
    kind: Mapped[str]  # model, tool or guardrail
    name: Mapped[str]
    ok: Mapped[bool]
    summary: Mapped[str]
    detail: Mapped[dict] = mapped_column(JSON)
    milliseconds: Mapped[int]
    rupees: Mapped[float]  # an estimate from list prices, so a decimal is fine here


class CallStore:
    def __init__(self, session: Session):
        self.session = session

    def get(self, call_id: str) -> Call | None:
        return self.session.get(Call, call_id)

    def lock(self, call_id: str) -> Call | None:
        """Get a call and make other tools for it wait. Two tools at once must not both change it.

        This works on Postgres. SQLite ignores it, and allows one writer at a time anyway.
        """
        return self.session.get(Call, call_id, with_for_update=True)

    def active_for(self, case_id: str) -> Call | None:
        query = select(Call).where(Call.case_id == case_id, Call.status == "active")
        return self.session.scalars(query).first()

    def for_case(self, case_id: str) -> list[Call]:
        query = select(Call).where(Call.case_id == case_id)
        return list(self.session.scalars(query.order_by(Call.started_at.desc())))

    def waiting_for_person(self, case_id: str) -> str | None:
        query = select(Call.needs_person).where(
            Call.case_id == case_id, Call.needs_person.is_not(None)
        )
        return self.session.scalars(query).first()

    def person_is_done(self, case_id: str) -> None:
        """Clear the handover from every call on this case. The audit store keeps the history."""
        self.session.execute(update(Call).where(Call.case_id == case_id).values(needs_person=None))

    def start(
        self, case_id: str, customer_name: str, language: str, prompt_version: str,
        greeting: str | None = None, channel: str = "text",
    ) -> Call:  # fmt: skip
        now = DeskSettings(self.session).now()
        # The attempt is counted when the call starts, so a dropped call still counts.
        attempt = CollectionsSystem(self.session).add_attempt(case_id, now)
        call = Call(
            id=uuid4().hex[:12],
            case_id=case_id,
            channel=channel,
            attempt_id=attempt.id,
            customer_name=customer_name,
            language=language,
            prompt_version=prompt_version,
            started_at=now,
            last_active=datetime.now(),
        )
        self.session.add(call)
        self.session.flush()
        # A voice call has no greeting yet. voice.py saves it when the call connects.
        if greeting:
            self.add_message(call, {"role": "assistant", "content": greeting})
        AuditStore(self.session).add(
            now,
            "call started",
            case_id,
            call_id=call.id,
            summary=f"{channel.capitalize()} call, prompt {prompt_version}",
        )
        return call

    def add_message(self, call: Call, body: dict) -> None:
        self.session.add(Message(call_id=call.id, body=body))
        call.last_active = datetime.now()
        self.session.flush()

    def messages(self, call: Call) -> list[dict]:
        query = select(Message.body).where(Message.call_id == call.id).order_by(Message.id)
        return list(self.session.scalars(query))

    def lines_spoken(self, call: Call) -> int:
        """How many times the agent has spoken. A request for a tool is not speech."""
        return sum(
            message["role"] == "assistant" and not message.get("tool_calls")
            for message in self.messages(call)
        )

    def add_step(
        self, call: Call, kind: str, name: str, ok: bool, summary: str,
        detail: dict | None = None, milliseconds: int = 0, rupees: float = 0,
    ) -> None:  # fmt: skip
        self.session.add(
            Step(
                call_id=call.id,
                kind=kind,
                name=name,
                ok=ok,
                summary=summary,
                detail=detail or {},
                milliseconds=milliseconds,
                rupees=rupees,
            )
        )
        self.session.flush()
        # Model calls are technical detail. What the agent did, and what we stopped, is audited.
        if kind != "model":
            AuditStore(self.session).add(
                DeskSettings(self.session).now(),
                name.replace("_", " "),
                call.case_id,
                call_id=call.id,
                summary=summary,
            )

    def steps(self, call: Call) -> list[Step]:
        query = select(Step).where(Step.call_id == call.id).order_by(Step.id)
        return list(self.session.scalars(query))

    def tools_done(self, call: Call) -> set[str]:
        """The tools that succeeded in this call. This is the proof of what was really done.

        "reminder" is added when a promise also arranged a reminder call.
        """
        worked = [step for step in self.steps(call) if step.kind == "tool" and step.ok]
        reminder = any("reminder_on" in step.detail["result"] for step in worked)
        return {step.name for step in worked} | ({"reminder"} if reminder else set())

    def unfinished_ticket(self, call: Call) -> str | None:
        """The kind of ticket the agent tried to open and never did, such as "hardship".

        A customer said they had lost their job before giving a date of birth. The ticket was refused,
        as it should be, and the agent never tried again. Nobody at the bank would have known.
        """
        kind = None
        for step in self.steps(call):
            if step.name == "open_ticket" and not step.ok:
                # The kind can be missing or wrong, if that is why the tool refused.
                inputs = step.detail["inputs"]
                kind = "problem"
                for possible in ("hardship", "dispute", "complaint"):
                    if f'"{possible}"' in inputs:
                        kind = possible
            elif step.name in ("open_ticket", "hand_to_human") and step.ok:
                kind = None  # a person knows about it now
        return kind

    def customer_lines(self, call: Call) -> int:
        """How many times the customer spoke."""
        return sum(message["role"] == "user" for message in self.messages(call))

    def claim_turn(self, call: Call) -> bool:
        """Allow one reply at a time. A double click must not run the agent twice.

        The check and the change are one database command, so two requests cannot both win.
        """
        now = datetime.now()
        too_old = now - TURN_CANNOT_TAKE_LONGER_THAN
        command = (
            update(Call)
            .where(
                Call.id == call.id,
                Call.status == "active",
                # A very old claim means the server stopped in mid-turn, so it can be taken over.
                Call.working_since.is_(None) | (Call.working_since < too_old),
            )
            .values(working_since=now)
        )
        claimed = self.session.execute(command).rowcount == 1
        self.session.commit()
        return claimed

    def finish(self, call: Call, dropped: bool = False) -> None:
        """Close a call. The outcome comes from what the tools did, not from what was said."""
        if call.status != "active":
            return
        # A safety net that does not depend on the model: an unfinished ticket goes to a person,
        # which also stops further calls.
        unfinished = self.unfinished_ticket(call)
        if unfinished and not call.needs_person:
            call.needs_person = (
                f"The call ended before a {unfinished} ticket was opened. Read the call"
            )
        done = self.tools_done(call)
        # The agent may also say it will help and then do nothing at all. That leaves no refused
        # ticket to find. So if nothing was done for the customer, a person reads the call.
        nothing_done = not done - {"verify_customer"}
        if nothing_done and not call.needs_person:
            if call.verified:
                call.needs_person = (
                    "The call ended with nothing done for the customer. Read the call"
                )
            # They may have asked for a person, and been asked for a date of birth instead. One line
            # is only a "hello", so it does not count. Neither does someone else who picked up.
            elif not call.wrong_person and self.customer_lines(call) >= 2:
                call.needs_person = (
                    "The call ended before we knew who it was, and nothing was done. Read the call"
                )
        found = [label for tool, label in OUTCOMES if tool in done]
        if call.needs_person and "handed to a person" not in found:
            found.append("handed to a person")
        if call.wrong_person:
            found.insert(0, "wrong person")
        call.outcome = found[0] if found else "no commitment"
        call.status = "dropped" if dropped else "ended"
        result = f"{call.outcome} (call dropped)" if dropped else call.outcome
        CollectionsSystem(self.session).set_attempt_result(call.attempt_id, result)
        AuditStore(self.session).add(
            DeskSettings(self.session).now(),
            f"call {call.status}",
            call.case_id,
            call_id=call.id,
            summary=result.capitalize(),
        )

    def close_abandoned(self) -> None:
        """A customer whose line dropped never presses End, so close calls that went silent."""
        query = select(Call).where(
            Call.status == "active", Call.last_active < datetime.now() - ABANDONED_AFTER
        )
        for call in self.session.scalars(query):
            self.finish(call, dropped=True)
