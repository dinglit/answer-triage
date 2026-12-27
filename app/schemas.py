"""Request models for the JSON API."""

from typing import Literal

from pydantic import BaseModel, Field


class ReviewPayload(BaseModel):
    decision: Literal["correct", "incorrect", "unsure"]
    corrected_answer: str | None = Field(default=None, max_length=500)
    note: str | None = Field(default=None, max_length=2000)
    reviewer: str | None = Field(default=None, max_length=80)


class PolicyPayload(BaseModel):
    accept_budget: float = Field(ge=0.20, le=0.90)
    quarantine_budget: float = Field(ge=0.00, le=0.30)
