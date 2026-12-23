"""Fills the simulated systems with made-up customers. Dates are set from today, so they never age.

Run it with: uv run python -m control_desk.seed
It deletes everything first, so it refuses to touch a database that is not marked as a demo.
"""

import os
from datetime import date, datetime, time, timedelta

from sqlalchemy.orm import Session

from . import calls  # noqa: F401  (its tables must be known before they can be emptied)
from .db import Base, SessionLocal, engine
from .systems.collections import Attempt, Case, Promise
from .systems.consent import ConsentRecord
from .systems.crm import Customer
from .systems.grievance import Ticket
from .systems.loans import Instalment, Loan
from .systems.payments import Payment
from .systems.settings import DeskSettings

# number, name, language, product, instalment in rupees, days late (negative means not due yet)
PEOPLE = [
    (1, "Ravi Kumar", "Hindi", "Personal loan", 12_500, 6),
    (2, "Priya Nair", "Malayalam", "Two-wheeler loan", 4_850, 9),
    (3, "Imran Shaikh", "Hindi", "Personal loan", 18_200, 14),
    (4, "Lakshmi Iyer", "Tamil", "Consumer loan", 3_999, 12),
    (5, "Suresh Patil", "Marathi", "Car loan", 21_300, 5),
    (6, "Anita Das", "Bengali", "Personal loan", 9_750, 18),
    (7, "Joseph Mathew", "Malayalam", "Two-wheeler loan", 5_200, 8),
    (8, "Kavita Rao", "Kannada", "Personal loan", 15_600, 11),
    (9, "Deepak Singh", "Hindi", "Car loan", 24_900, 43),
    (10, "Meena Joshi", "Hindi", "Consumer loan", 6_400, -2),
    (11, "Arif Khan", "English", "Personal loan", 11_000, 7),
    (12, "Sunita Yadav", "Hindi", "Two-wheeler loan", 4_300, 4),
]


def fill(session: Session) -> None:
    # Everything below is set relative to today, so "6 days late" is always 6 days late.
    now = DeskSettings(session).now()
    today = now.date()
    yesterday = datetime.combine(today - timedelta(days=1), time(11, 0))

    for number, name, language, product, amount, days_late in PEOPLE:
        # :02 pads the number to two digits, so 1 becomes CU01, LN01 and CASE01.
        customer_id, loan_id, case_id = f"CU{number:02}", f"LN{number:02}", f"CASE{number:02}"
        # These numbers cannot be dialled: no Indian mobile number starts with 0.
        phone = f"+9100000000{number:02}"
        # An easy pattern, so a tester can remember it: customer 3 was born on 3 March 1983.
        birth_date = date(1980 + number, number, number)
        session.add(
            Customer(
                id=customer_id, name=name, phone=phone, language=language, birth_date=birth_date
            )
        )
        session.add(Loan(id=loan_id, customer_id=customer_id, product=product))
        session.add(Case(id=case_id, loan_id=loan_id))
        if number != 11:  # case 11 has no consent record
            session.add(ConsentRecord(customer_id=customer_id, voice_allowed=number != 8))
        session.flush()  # loans and cases must exist before rows that point at them
        due = today - timedelta(days=days_late)
        session.add(Instalment(loan_id=loan_id, due_date=due, amount=amount))

    # Case 2 paid by UPI, but the money is not matched to the loan.
    session.add(
        Payment(
            id="UPI-7741",
            payer_phone="+910000000002",
            amount=4_850,
            method="UPI",
            received_at=yesterday,
        )
    )
    # Case 3 also paid, but from a relative's phone. The desk cannot see that before the call.
    # The agent finds it when the customer gives the amount and the day.
    session.add(
        Payment(
            id="UPI-7752",
            payer_phone="+910000000099",
            amount=18_200,
            method="UPI",
            received_at=yesterday,
        )
    )
    # Case 1 also paid from someone else's phone, but two payments of that amount came on that day.
    # The amount and the day do not settle it, so the agent has to ask for the last four digits.
    for reference, payer in (("UPI-8810", "+910000000097"), ("UPI-8826", "+910000000098")):
        session.add(
            Payment(
                id=reference, payer_phone=payer, amount=12_500, method="UPI", received_at=yesterday
            )
        )
    # Case 4 promised to pay in two days.
    session.add(
        Promise(
            case_id="CASE04",
            amount=3_999,
            pay_by=today + timedelta(days=2),
            covers_up_to=today,
        )
    )
    # Case 5 disputes a charge.
    session.add(
        Ticket(
            id="GR-101",
            loan_id="LN05",
            kind="dispute",
            summary="Says the late fee was charged twice",
            opened_at=yesterday,
        )
    )
    # Case 6 has had a death in the family.
    session.get(Customer, "CU06").care_flag = "bereavement"
    # Case 7 has been called five times in the last week.
    for days_ago in range(1, 6):
        at = datetime.combine(today - timedelta(days=days_ago), time(10, 30))
        session.add(Attempt(case_id="CASE07", at=at, result="no answer"))
    # Case 12 broke a promise, so a person takes over.
    session.add(
        Promise(
            case_id="CASE12",
            amount=4_300,
            pay_by=today - timedelta(days=1),
            covers_up_to=today,
            status="broken",
        )
    )


def reset(session: Session) -> None:
    # Empty the tables in reverse order, so rows that point at others go first.
    for table in reversed(Base.metadata.sorted_tables):
        session.execute(table.delete())
    session.expire_all()
    fill(session)


# This part runs only when the file is started directly, not when another file imports it.
if __name__ == "__main__":
    if engine.dialect.name != "sqlite" and os.getenv("DEMO_DATABASE") != "yes":
        raise SystemExit("This deletes every row. Set DEMO_DATABASE=yes if that is what you want.")
    # Dropping the tables too means a database from an older version is brought up to date.
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal.begin() as session:
        fill(session)
    print(f"Loaded {len(PEOPLE)} made-up customers.")
