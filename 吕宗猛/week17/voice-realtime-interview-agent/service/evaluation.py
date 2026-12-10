"""Final interview evaluation orchestration and archive persistence."""
from uuid import uuid4

from models import (
    ArchivedSessionConfig,
    EvaluateInterviewRequest,
    EvaluateInterviewResponse,
    InterviewArchiveMetadata,
    InterviewEvaluationReport,
    InterviewTranscriptEntry,
    JEVInterviewState,
    JEVResult,
)

from agent.base.jev_client import JEVClient
from agent.post_interview_evaluator import PostInterviewEvaluator
from config import JEV_MODEL, JEV_URL, jev_api_key
from storage.archive import SessionArchive
from utils.time import now_iso
from .report import assemble_interview_report
from .summary import render_interview_summary


def evaluate_interview(request: EvaluateInterviewRequest) -> EvaluateInterviewResponse:
    try:
        archive = SessionArchive(request.session_id)
    except ValueError as exc:
        raise ValueError("session not found") from exc
    if not archive.exists():
        raise ValueError("session not found")

    # 归档是评估输入与结果的唯一持久来源；锁覆盖缓存检查到写回，避免并发重复计分。
    with archive.exclusive():
        report = archive.read_json("report.json", model_type=InterviewEvaluationReport)
        transcript = [
            InterviewTranscriptEntry.model_validate(item)
            for item in archive.read_json("transcript.json", [])
        ]
        retryable = report is not None and not report.insufficient_interview and (
            not report.jev.available if report.jev else report.overall_score is None
        )
        if report is None or request.force or retryable:
            metadata = archive.read_json("metadata.json", model_type=InterviewArchiveMetadata)
            if metadata is None or metadata.status not in ("completed", "failed"):
                raise ValueError("interview has not finished")
            config = archive.read_json("session_config.json", model_type=ArchivedSessionConfig)
            if config is None:
                raise ValueError("session archive configuration not found")
            evidence_length = sum(ch.isalnum() for item in transcript if item.role == "user" for ch in item.text)
            if evidence_length < 30:
                result = JEVResult(available=False, insufficient_interview=True)
            else:
                evaluator = PostInterviewEvaluator(
                    client=JEVClient(url=JEV_URL, model=JEV_MODEL), api_key=jev_api_key())
                result = evaluator.evaluate(
                    state=JEVInterviewState(
                        job_description=archive.read_text("job_description.txt"),
                        candidate_resume=archive.read_text("resume.txt"),
                        evaluation_criteria=config.evaluation_criteria,
                        domain_terms=config.domain_terms,
                        transcript=transcript,
                    ),
                    questions=config.questions,
                )
            if report and report.jev and report.jev.available and not result.available and not result.insufficient_interview:
                raise ValueError("本次重评失败，已保留原有报告")
            report = assemble_interview_report(config.questions, result)
            report.revision = uuid4().hex
            # Suggestions refer to a specific final evaluation. Invalidate them on re-scoring.
            archive.write_json("report.json", report)
            (archive.path / "advice.json").unlink(missing_ok=True)
            archive.update_metadata(
                report_generated_at=now_iso(),
                overall_score=report.overall_score,
                report_available=result.available,
            )
        config = archive.read_json("session_config.json", model_type=ArchivedSessionConfig) or ArchivedSessionConfig()
        # Reports written before the programmatic aggregate was introduced stored
        # JEV's independent overall score in `overall_score`. Rebuild those reports
        # from their saved dimension scores so history uses the same aggregation.
        if (
            report.model_overall_score is None
            and report.jev is not None
            and report.jev.scores.get("overall") is not None
        ):
            report = assemble_interview_report(config.questions, report.jev)
            archive.write_json("report.json", report)
            archive.update_metadata(overall_score=report.overall_score)
        metadata = archive.read_json("metadata.json", model_type=InterviewArchiveMetadata) or InterviewArchiveMetadata(
            session_id=archive.id,
            created_at="",
            updated_at="",
        )
        archive.write_text("summary.md", render_interview_summary(
            metadata=metadata,
            config=config,
            job_description=archive.read_text("job_description.txt"),
            role_summary=archive.read_text("role_summary.txt"),
            transcript=transcript,
            report=report,
            advice=archive.current_advice(report),
        ))
    return EvaluateInterviewResponse(answers=report, turn_count=len(transcript))
