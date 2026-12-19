"""Structured AI output schemas. All LLM output is validated against these before use."""
from __future__ import annotations

from pydantic import BaseModel, Field, field_validator

CATEGORIES = ["topics", "insights", "ideas", "decisions", "commitments", "action_items", "risks", "questions",
              "follow_ups"]
CATEGORY_SINGULAR = {"topics": "topic", "insights": "insight", "ideas": "idea", "decisions": "decision",
                     "commitments": "commitment", "action_items": "action_item", "risks": "risk",
                     "questions": "question", "follow_ups": "follow_up"}
DEFAULT_STATEMENT_TYPE = {"topic": "discussed", "insight": "discussed", "idea": "suggested", "decision": "decided",
                          "commitment": "decided", "action_item": "suggested", "risk": "discussed",
                          "question": "discussed", "follow_up": "suggested"}


class AnalysisItem(BaseModel):
    text: str = Field(min_length=2, max_length=1200)
    segments: list[int] = Field(default_factory=list)
    speaker: str | None = None
    owner_hint: str | None = None
    due_hint: str | None = None
    confidence: float = Field(default=0.6, ge=0, le=1)

    @field_validator("text")
    @classmethod
    def strip(cls, v: str) -> str:
        return v.strip()


class MeetingAnalysis(BaseModel):
    executive_summary: str = Field(default="", max_length=4000)
    topics: list[AnalysisItem] = Field(default_factory=list)
    insights: list[AnalysisItem] = Field(default_factory=list)
    ideas: list[AnalysisItem] = Field(default_factory=list)
    decisions: list[AnalysisItem] = Field(default_factory=list)
    commitments: list[AnalysisItem] = Field(default_factory=list)
    action_items: list[AnalysisItem] = Field(default_factory=list)
    risks: list[AnalysisItem] = Field(default_factory=list)
    questions: list[AnalysisItem] = Field(default_factory=list)
    follow_ups: list[AnalysisItem] = Field(default_factory=list)


class ProjectDraft(BaseModel):
    title: str = Field(min_length=3, max_length=300)
    problem_statement: str = ""
    objectives: list[str] = Field(default_factory=list)
    expected_outcomes: list[str] = Field(default_factory=list)
    scope: str = ""
    success_criteria: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)
