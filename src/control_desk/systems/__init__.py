"""Simulated bank systems.

Each file is one system: its tables, and an adapter class that is the only way in.
In a real deployment the adapter's methods stay the same, and their insides call the bank's API.
"""

from . import audit, collections, consent, crm, grievance, loans, outage, payments, settings

__all__ = [
    "audit", "collections", "consent", "crm", "grievance", "loans", "outage", "payments", "settings",
]  # fmt: skip
