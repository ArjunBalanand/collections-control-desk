"""Runs steps 1 and 2 for every case, and records each decision when asked."""

from dataclasses import dataclass

from sqlalchemy.orm import Session

from .bank_policy import BankPolicy
from .facts import CaseFacts, Shown, gather, still_known
from .policy_gate import Decision, could_not_check, decide
from .systems.audit import AuditStore
from .systems.collections import CollectionsSystem
from .systems.outage import SystemDown
from .systems.settings import DeskSettings


# One line on the worklist: the facts, the decision made from them, and what to show.
@dataclass(frozen=True)
class Row:
    case_id: str
    facts: CaseFacts | None  # None when a bank system was down and we could not read them
    decision: Decision
    shown: CaseFacts | Shown  # all the facts, or the ones that can still be read


def judge(session: Session, case_id: str, policy: BankPolicy) -> Row:
    try:
        # Step 1, then step 2.
        facts = gather(session, case_id, policy)
        return Row(case_id, facts, decide(facts, policy), shown=facts)
    except SystemDown as problem:
        # One missing fact is enough to stop the call. Staff can still see the rest.
        shown = still_known(session, case_id, policy)
        return Row(case_id, None, could_not_check(str(problem)), shown)


def build(session: Session, policy: BankPolicy) -> list[Row]:
    # Judge every case. This is simple but asks the database several questions per case.
    # It suits a demo. A bank with lakhs of cases would gather the facts in bulk.
    return [judge(session, case.id, policy) for case in CollectionsSystem(session).cases()]


def record(session: Session, rows: list[Row]) -> None:
    # Save the outcome, the reason and the failed rules, so the decision can be explained later.
    audit = AuditStore(session)
    now = DeskSettings(session).now()
    for row in rows:
        audit.add(
            now,
            "gate decision",
            row.case_id,
            summary=f"{row.decision.next_step}: {row.decision.main_reason}",
            next_step=row.decision.next_step,
            reason=row.decision.main_reason,
            failed_rules=[check.rule for check in row.decision.checks if not check.passed],
        )
