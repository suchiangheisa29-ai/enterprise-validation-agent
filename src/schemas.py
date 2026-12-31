"""Strict data shapes shared by the whole app."""
from typing import Literal

from pydantic import BaseModel, ConfigDict

RuleId = Literal["R1", "R2", "R3", "R4", "R5", "R6"]
Severity = Literal["critical", "high", "medium"]


class StrictModel(BaseModel):
    """No type guessing, no extra fields, no edits after creation."""
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)


class Violation(StrictModel):
    """One rule broken by one row."""
    record_id: str
    rule_id: RuleId
    severity: Severity
    field: str
    evidence: str
    expected: str
    actual: str


class NotChecked(StrictModel):
    """A rule that could not run because a value was missing or unreadable."""
    record_id: str
    rule_id: RuleId
    field: str
    reason: str
