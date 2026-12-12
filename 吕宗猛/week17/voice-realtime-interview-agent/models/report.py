"""Interview evaluation report data models."""
from typing import Any, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field

from .common import FlexibleModel
from .jev import JEVResult


class InterviewDimensionScore(BaseModel):
    dimension: str
    score: Optional[Union[int, float]] = None
    comment: Optional[str] = None


class InterviewQuestionResult(BaseModel):
    focus: str = ""
    expected_points: list[str] = Field(default_factory=list)
    question: str
    category: str = ""
    status: str = "unknown"
    score: Optional[Union[int, float]] = None


class InterviewEvaluationReport(FlexibleModel):
    insufficient_interview: bool = False
    notice: str = ""
    revision: str = ""
    overall_score: Optional[Union[int, float]] = None
    model_overall_score: Optional[Union[int, float]] = None
    dimension_scores: list[InterviewDimensionScore] = Field(default_factory=list)
    question_results: list[InterviewQuestionResult] = Field(default_factory=list)
    jev: Optional[JEVResult] = None


class ArchivedEvaluationRecord(FlexibleModel):
    ts: Optional[str] = None
    answer: Optional[str] = None
    evaluation: dict[str, Any] = Field(default_factory=dict)



class AdviceModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RoleGapItem(AdviceModel):
    jd_requirement: str
    current_gap: str
    priority: Literal["high", "medium", "low"]


class QuestionCoachingItem(AdviceModel):
    question_index: int
    evidence_quote: str
    strengths: list[str]
    missing_points: list[str]
    better_answer_framework: str


class ActionPlanItem(AdviceModel):
    horizon: Literal["short_term_1_3d", "mid_term", "resume_warning"]
    title: str
    action: str


class InterviewAdviceReport(AdviceModel):
    executive_summary: str
    role_gaps: list[RoleGapItem]
    strengths: list[str]
    improvements: list[str]
    question_coaching: list[QuestionCoachingItem]
    action_plan: list[ActionPlanItem]
    communication_habits: list[str]
    caveat: str
