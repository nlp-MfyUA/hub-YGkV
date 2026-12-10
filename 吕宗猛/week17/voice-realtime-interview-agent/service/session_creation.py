"""Creation of realtime voice interview sessions."""
from agent.realtime_interviewer_prompt import build_instructions
from models import ArchivedSessionConfig, CreateVoiceSessionRequest, CreateVoiceSessionResponse, DuplexSessionConfig

from config import MAX_CALL_SECONDS, env_api_key
from storage.archive import SessionArchive, new_session_id
from .session import STATE


def create_voice_session(request: CreateVoiceSessionRequest) -> CreateVoiceSessionResponse:
    api_key = request.api_key.strip() or env_api_key()
    if not api_key:
        raise ValueError("api_key is required (页面填写或 .env 配置 DOUBAO_API_KEY)")

    archive_id = request.archive_id.strip()
    if archive_id:
        archive = SessionArchive(archive_id)
        if not archive.exists():
            raise ValueError("面试准备档案不存在，请重新准备面试")
    else:
        archive = SessionArchive.create(metadata={"status": "prepared"})

    with archive.exclusive():
        if not archive.exists():
            raise ValueError("面试准备档案不存在")
        metadata = archive.read_json("metadata.json", {})
        status = metadata.get("status")
        if status in {"preparing", "preparation_failed"}:
            raise ValueError("面试资料尚未准备完成")
        if status != "prepared":
            reusable = status in {"starting", "failed"} and not metadata.get("turn_count") and not STATE.get(archive.id)
            if reusable:
                previous = STATE.get_for_events(archive.id)
                if previous and previous.closed.is_set():
                    STATE.release(archive.id, previous)
            else:
                archive = archive.clone_preparation()
        return _start(request, api_key, archive)


def _start(request, api_key, archive):
    archive_id = archive.id
    topic = archive.read_text("job_description.txt").strip() or request.job_description.strip() or request.topic.strip()
    resume = archive.read_text("resume.txt").strip() or request.resume.strip()
    plan = archive.read_json("plan.json", {}) or {}
    domain_terms = plan.get("domain_terms", [])
    title = request.title.strip() if "title" in request.model_fields_set else ""
    title = title or plan.get("role_title") or archive.read_json("metadata.json", {}).get("title") or "模拟面试"
    prep = archive.read_json("preparation_request.json", {}) or {}
    style = request.interview_style or plan.get("interview_style") or prep.get("interview_style", "standard")
    criteria = request.evaluation_criteria.strip() or archive.read_text("evaluation_criteria.txt")
    question_payloads = [
        item.model_dump(mode="json", exclude_unset=True) if hasattr(item, "model_dump") else item
        for item in (request.questions or plan.get("questions", []))
    ]
    questions = [
        item for item in question_payloads
        if (item.get("question") if isinstance(item, dict) else item)
    ]
    instructions = build_instructions(
        topic,
        questions,
        request.agent_role.strip(),
        request.opening.strip(),
        request.closing.strip(),
        candidate_resume=resume,
        interview_style=style,
    )
    # 用户填写的密钥只传给当前内存会话；归档配置仅保存不含密钥的会话参数。
    config_data = request.model_dump(mode="python", exclude={"api_key"})
    config_data.update(api_key=api_key, archive_id=archive_id, topic=topic, questions=questions, instructions=instructions)
    config_data.update(title=title, resume=resume, domain_terms=domain_terms, evaluation_criteria=criteria)
    session_config = DuplexSessionConfig.model_validate(config_data)

    archive.write_text("job_description.txt", topic)
    archive.write_text("resume.txt", resume)
    archive.write_text("evaluation_criteria.txt", criteria)
    if plan and questions and all(isinstance(item, dict) for item in questions):
        plan.update(questions=questions, interview_style=style)
        if request.evaluation_criteria.strip() and request.evaluation_criteria.strip() != "、".join(plan.get("evaluation_criteria", [])):
            plan["evaluation_criteria"] = [criteria]
        archive.write_json("plan.json", plan)
    archive.write_json("session_config.json", ArchivedSessionConfig(
        interview_style=style,
        record_audio=request.record_audio,
        title=title,
        questions=questions,
        evaluation_criteria=criteria,
        domain_terms=domain_terms,
    ))
    archive.update_metadata(status="starting", title=title, question_count=len(questions))
    try:
        session = STATE.create(session_config)
    except Exception:
        archive.update_metadata(status="failed")
        raise
    return CreateVoiceSessionResponse(session_id=session.id, has_env_key=bool(env_api_key()), max_call_seconds=MAX_CALL_SECONDS)
