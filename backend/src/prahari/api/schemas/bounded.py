"""Bounded string item types for request list fields (R14)."""

from __future__ import annotations

from typing import Annotated

from fastapi import Path
from pydantic import StringConstraints

# Reason codes are upper-snake identifiers from the policy/SOP vocabularies.
ReasonCode = Annotated[str, StringConstraints(min_length=1, max_length=64, pattern=r"^[A-Z0-9_]+$")]
# Transaction references / RRNs as issued by the bank rails.
TxnRef = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
# Opaque document references (storage keys or evidence ids).
DocumentRef = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=256)]
# Canonical evidence ids, `EV:<KIND>:<id>`.
EvidenceId = Annotated[
    str, StringConstraints(min_length=6, max_length=160, pattern=r"^EV:[A-Z]+:[A-Za-z0-9_\-:.]+$")
]


# Path parameters (R14): customer external refs match the DB check (1..64); account refs are
# `IFSC:account_number` or an external ref.
CustomerRef = Annotated[str, Path(min_length=1, max_length=64)]
AccountRef = Annotated[str, Path(min_length=1, max_length=96)]
