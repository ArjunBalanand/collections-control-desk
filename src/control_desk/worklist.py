"""Runs steps 1 and 2 for every case, and records each decision when asked."""

from dataclasses import dataclass

from sqlalchemy.orm import Session

from .bank_policy import BankPolicy
from .facts import CaseFacts, gather
from .policy_gate import Decision, decide
from .systems.audit import AuditStore
from .systems.collections import CollectionsSystem


# One line on the worklist: the facts and the decision made from them.
@dataclass(frozen=True)
class Row:
    facts: CaseFacts
    decision: Decision


def judge(session: Session, case_id: str, policy: BankPolicy) -> Row:
    # Step 1, then step 2.
    facts = gather(session, case_id, policy)
    return Row(facts, decide(facts, policy))


def build(session: Session, policy: BankPolicy) -> list[Row]:
    # Judge every case. This is simple but asks the database several questions per case.
    # It suits a demo. A bank with lakhs of cases would gather the facts in bulk.
    return [judge(session, case.id, policy) for case in CollectionsSystem(session).cases()]


def record(session: Session, rows: list[Row]) -> None:
    # Save the outcome, the reason and the failed rules, so the decision can be explained later.
    audit = AuditStore(session)
    for row in rows:
        audit.add(
            row.facts.now,
            "gate decision",
            row.facts.case_id,
            next_step=row.decision.next_step,
            reason=row.decision.main_reason,
            failed_rules=[check.rule for check in row.decision.checks if not check.passed],
        )
