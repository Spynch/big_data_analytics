"""Stable keys defined in contracts/dv_schema.yaml."""

import re
from hashlib import sha256

RECORD_SOURCE = "social_network"
MAX_ID = 2**63 - 1
DOMAIN_ARITY = {
    "person": 1,
    "group": 1,
    "message": 1,
    "chat_owner": 2,
    "person_chat": 2,
    "message_group": 2,
}


def canonical_id(value: int | str) -> int:
    if isinstance(value, str):
        digits = value.strip()
        if not re.fullmatch(r"[0-9]+", digits):
            raise ValueError("ID must contain ASCII decimal digits")
        digits = digits.lstrip("0") or "0"
        if len(digits) > len(str(MAX_ID)):
            raise ValueError("ID exceeds BIGINT range")
        value = int(digits)
    if type(value) is not int or not 0 <= value <= MAX_ID:
        raise ValueError("ID must be a non-negative BIGINT")
    return value


def hash_key(domain: str, *ids: int | str) -> str:
    if DOMAIN_ARITY.get(domain) != len(ids):
        raise ValueError(f"Unknown domain or wrong key arity: {domain!r}")
    parts = (RECORD_SOURCE, domain, *(str(canonical_id(value)) for value in ids))
    return sha256("|".join(parts).encode("utf-8")).hexdigest()
