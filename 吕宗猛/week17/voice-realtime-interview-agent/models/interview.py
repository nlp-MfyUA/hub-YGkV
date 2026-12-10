"""Interview preparation and question data models."""
from typing import Literal, Union

from pydantic import BaseModel, Field


InterviewStyle = Literal["standard", "tech_deep", "system_design", "hr_behavioral", "stress"]
STYLE_GUIDANCE = {
    "standard": "按岗位要求均衡提问。",
    "tech_deep": "重点追问实现细节、验证方法和技术取舍。",
    "system_design": "围绕规模、约束、架构与故障恢复追问。",
    "hr_behavioral": "围绕具体情境、个人行动与结果讨论协作。",
    "stress": "礼貌地质询假设、追问反例，避免人身施压。",
}


class InterviewQuestion(BaseModel):
    """单道生成题及其内部考察点、回答覆盖参考项。"""
    question: str
    category: Literal["technical", "non_technical"]
    focus: str
    expected_points: list[str]


class InterviewPlan(BaseModel):
    """供前后端传递的岗位摘要、题目计划和评价维度结构。"""
    interview_style: InterviewStyle = "standard"
    extracted_job_description: str = ""
    extracted_resume_text: str = ""
    domain_terms: list[str] = Field(default_factory=list)
    role_title: str
    role_summary: str
    questions: list[InterviewQuestion]
    evaluation_criteria: list[str]


class InterviewPreparationRequest(BaseModel):
    interview_style: InterviewStyle = "standard"
    job_title: str = ""
    technical_question_count: int = 0
    nontechnical_question_count: int = 0
    difficulty: Literal["easy", "medium", "hard"] = "medium"
    resume_source: str = "pasted text"
    resume_images: list[str] = Field(default_factory=list)
    job_screenshots: list[str] = Field(default_factory=list)


class ArchivedSessionConfig(BaseModel):
    record_audio: bool = False
    domain_terms: list[str] = Field(default_factory=list)
    interview_style: InterviewStyle = "standard"
    title: str = "模拟面试"
    questions: list[Union[InterviewQuestion, str]] = Field(default_factory=list)
    evaluation_criteria: str = ""

