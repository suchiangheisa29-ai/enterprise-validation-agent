"""Strict data shapes shared by the whole app."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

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


class Explanation(StrictModel):
    """Plain-language note about one violation. It never changes pass or fail."""
    record_id: str
    rule_id: RuleId
    explanation: str = Field(min_length=1)
    suggested_fix: str = Field(min_length=1)
    confidence: float = Field(ge=0, le=1)


class JudgeScore(StrictModel):
    """The LLM judge's marks for one explanation."""
    case_id: str
    accuracy: int = Field(ge=1, le=5)
    clarity: int = Field(ge=1, le=5)
    actionability: int = Field(ge=1, le=5)
