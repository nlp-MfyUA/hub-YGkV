"""Generate and cache coaching without delaying access to the final scores."""
from agent.base.llm_client import LLMClient
from agent.post_interview_advisor import PostInterviewAdvisor
from config import openai_env
from models import ArchivedSessionConfig, InterviewArchiveMetadata, InterviewEvaluationReport, InterviewTranscriptEntry
from storage.archive import SessionArchive
from .summary import render_interview_summary


def generate_advice(request):
    archive = SessionArchive(request.session_id)
    with archive.advice_generation():
        with archive.exclusive():
            if not archive.exists():
                raise ValueError("面试归档不存在")
            report = archive.read_json("report.json", model_type=InterviewEvaluationReport)
            if report is None:
                raise ValueError("请先生成 JEV 终评")
            if report.insufficient_interview or not (report.jev and report.jev.available):
                return {"ok": True, "advice": None, "notice": report.notice or "JEV 评分暂不可用，请先重新评估"}
            existing = archive.current_advice(report)
            if existing and not request.force:
                return {"ok": True, "advice": existing}
            job = archive.read_text("job_description.txt")
            resume = archive.read_text("resume.txt")
            plan = archive.read_json("plan.json", {})
            transcript = [InterviewTranscriptEntry.model_validate(x) for x in archive.read_json("transcript.json", [])]
            config = archive.read_json("session_config.json", model_type=ArchivedSessionConfig) or ArchivedSessionConfig()
            metadata = archive.read_json("metadata.json", model_type=InterviewArchiveMetadata)
            role = archive.read_text("role_summary.txt")
        key, url, model = openai_env()
        advisor = PostInterviewAdvisor(LLMClient(api_key=key, base_url=url, model=model))
        advice = advisor.generate(job_description=job, resume=resume, plan=plan, transcript=transcript, report=report)
        data = advice.model_dump(mode="json")
        with archive.exclusive():
            latest = archive.read_json("report.json", model_type=InterviewEvaluationReport)
            if latest != report:
                raise ValueError("终评已更新或归档已移除，请重新生成建议")
            summary = render_interview_summary(metadata=metadata, config=config, job_description=job, role_summary=role,
                                               transcript=transcript, report=report, advice=data)
            archive.write_text("summary.md", summary)
            archive.write_json("advice.json", {**data, "_report_revision": report.revision})
        return {"ok": True, "advice": data}
