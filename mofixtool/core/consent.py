"""Ownership verification + consent gate.

No destructive operation (factory reset, flash, userdata wipe) may run
until this gate passes. The gate records WHO authorised it, WHAT proof of
ownership was seen, and WHETHER the customer accepted that their data will
be erased. This is both a safety control and the shop's legal protection.

Important boundary: this module gates *legitimate* operations on a device
the customer owns. It does NOT, and must not, defeat Google/Samsung account
protection (FRP). FRP state is detected elsewhere and surfaced to the
technician as recovery guidance, never bypassed.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class ProofKind(str, Enum):
    PURCHASE_RECEIPT = "purchase_receipt"   # original sale receipt
    ID_MATCH = "id_match"                   # customer ID on file matches ticket
    SHOP_SOLD = "shop_sold"                 # this shop sold the device (in DB)
    OTHER = "other"


@dataclass
class ConsentRecord:
    ticket_id: str
    serial: str
    technician: str
    customer_name: str
    ownership_proof: ProofKind
    proof_note: str = ""
    data_wipe_accepted: bool = False
    customer_signature: str = ""   # name typed / signature capture reference
    created: float = field(default_factory=time.time)

    def is_valid_for_destructive(self) -> tuple[bool, str]:
        if not self.technician:
            return False, "Farsamayaqaanka lama cayimin."
        if not self.customer_name:
            return False, "Macmiilka lama cayimin."
        if self.ownership_proof is None:
            return False, "Caddaynta milkiyadda lama gelin."
        if not self.data_wipe_accepted:
            return False, ("Macmiilku weli ma aqbalin in xogta la tirtiri doono. "
                           "Samee backup ama hel saxiixa macmiilka.")
        if not self.customer_signature:
            return False, "Saxiixa macmiilka ayaa maqan."
        return True, "Consent waa dhammaystiran."


class ConsentError(RuntimeError):
    pass


def require_consent(record: Optional[ConsentRecord]) -> ConsentRecord:
    """Raise unless a complete, valid consent record is present."""
    if record is None:
        raise ConsentError("Consent-ka milkiyadda ayaa gebi ahaanba maqan.")
    ok, why = record.is_valid_for_destructive()
    if not ok:
        raise ConsentError(why)
    return record
