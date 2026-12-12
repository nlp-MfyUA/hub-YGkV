"""Interview plan preparation and input archiving."""
import base64
import binascii
from pathlib import Path

from agent.base.llm_client import LLMClient
from agent.interview_preparation import InterviewQuestionAgent
from models import InterviewPreparationRequest, PrepareInterviewRequest, PrepareInterviewResponse

from config import openai_env
from storage.archive import SessionArchive, new_session_id
from utils.time import now_iso
from .documents import DOCUMENT_PARSER

MAX_JOB_IMAGE_BYTES = 8 * 1024 * 1024
MAX_JOB_IMAGES_TOTAL_BYTES = 10 * 1024 * 1024
MAX_RESUME_BYTES = 8 * 1024 * 1024
MAX_RESUME_IMAGE_BYTES = 8 * 1024 * 1024
MAX_RESUME_IMAGES_TOTAL_BYTES = 10 * 1024 * 1024
DIFFICULTY_LABELS = {"easy": "基础", "medium": "中等", "hard": "进阶"}
IMAGE_EXTENSIONS = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}
IMAGE_TEXT_MISSING_MARKERS = (
    "无法清晰识别", "无法辨识", "无法识别", "未能提取", "未能逐字提取",
    "未提供可解析", "缩略图文字过小", "正文文字无法",
)


def _image_text_missing(extracted: str) -> bool:
    """判断模型是否明确表示图片中没有可读文字，避免把说明性文字当成岗位或简历原文。"""
    text = (extracted or "").strip()
    if not text:
        return True
    return any(marker in text for marker in IMAGE_TEXT_MISSING_MARKERS)


def _decode_base64(value: str, label: str) -> bytes:
    try:
        return base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError(f"{label}内容无效") from exc


def prepare_interview(request: PrepareInterviewRequest) -> PrepareInterviewResponse:
    """Validate uploaded bytes, persist source material, and generate a typed plan."""
    screenshots = []
    screenshot_bytes = []
    total_image_bytes = 0
    for image in request.job_screenshots:
        # 按解码后的真实字节数限额，避免 Base64 字符串长度与文件大小不一致。
        content = _decode_base64(image.content_base64, "岗位截图")
        if not content or len(content) > MAX_JOB_IMAGE_BYTES:
            raise ValueError("每张岗位截图不能超过 8 MB")
        total_image_bytes += len(content)
        if total_image_bytes > MAX_JOB_IMAGES_TOTAL_BYTES:
            raise ValueError("岗位截图合计不能超过 10 MB")
        screenshot_bytes.append(content)
        screenshots.append({"mime_type": image.mime_type, "content_base64": image.content_base64})

    resume_file = None
    resume_extension = ""
    if request.resume_document:
        resume_file = _decode_base64(request.resume_document.content_base64, "简历文件")
        if not resume_file or len(resume_file) > MAX_RESUME_BYTES:
            raise ValueError("简历文件不能超过 8 MB")
        resume_extension = Path(request.resume_document.filename).suffix.lower()

    resume_image_bytes = []
    total_resume_image_bytes = 0
    for image in request.resume_images:
        content = _decode_base64(image.content_base64, "简历图片")
        if not content or len(content) > MAX_RESUME_IMAGE_BYTES:
            raise ValueError("每张简历图片不能超过 8 MB")
        total_resume_image_bytes += len(content)
        if total_resume_image_bytes > MAX_RESUME_IMAGES_TOTAL_BYTES:
            raise ValueError("简历图片合计不能超过 10 MB")
        resume_image_bytes.append(content)

    title = request.title.strip() or "模拟面试"
    archive = SessionArchive.create(new_session_id(), {
        "status": "preparing",
        "title": title,
        "technical_question_count": request.technical_question_count,
        "nontechnical_question_count": request.nontechnical_question_count,
        "difficulty": request.difficulty,
    })
    archive.write_text("job_description.txt", request.job_description.strip())
    resume_text = request.resume.strip()
    if not resume_text and resume_file:
        resume_text = DOCUMENT_PARSER.parse(request.resume_document.filename, resume_file)
    archive.write_text("resume.txt", resume_text)
    if resume_file:
        archive.write_bytes("resume_original" + resume_extension, resume_file)
    resume_image_files = []
    for index, (image, content) in enumerate(zip(request.resume_images, resume_image_bytes), 1):
        filename = f"resume_image_{index:02d}{IMAGE_EXTENSIONS[image.mime_type]}"
        resume_image_files.append(filename)
        archive.write_bytes(filename, content)
    screenshot_files = []
    for index, (image, content) in enumerate(zip(request.job_screenshots, screenshot_bytes), 1):
        filename = f"job_screenshot_{index:02d}{IMAGE_EXTENSIONS[image.mime_type]}"
        screenshot_files.append(filename)
        archive.write_bytes(filename, content)
    if request.resume_document:
        resume_source = request.resume_document.filename
    elif resume_image_files:
        resume_source = ", ".join(
            image.filename or archived_name
            for image, archived_name in zip(request.resume_images, resume_image_files)
        )
    else:
        resume_source = "pasted text"
    archive.write_json("preparation_request.json", InterviewPreparationRequest(
        job_title=request.title,
        interview_style=request.interview_style,
        technical_question_count=request.technical_question_count,
        nontechnical_question_count=request.nontechnical_question_count,
        difficulty=request.difficulty,
        resume_source=resume_source,
        resume_images=resume_image_files,
        job_screenshots=screenshot_files,
    ))

    api_key, base_url, model = openai_env()
    try:
        question_agent = InterviewQuestionAgent(
            llm_client=LLMClient(model=model, api_key=api_key, base_url=base_url),
        )
        plan = question_agent.generate_plan(
            job_description=request.job_description.strip(),
            resume=resume_text,
            technical_question_count=request.technical_question_count,
            nontechnical_question_count=request.nontechnical_question_count,
            difficulty=DIFFICULTY_LABELS[request.difficulty],
            interview_style=request.interview_style,
            resume_images=[
                {"mime_type": image.mime_type, "content_base64": image.content_base64}
                for image in request.resume_images
            ],
            job_screenshots=screenshots,
        )
        plan.interview_style = request.interview_style
        for name, supplied, images, extracted in (
            ("resume.txt", resume_text, resume_image_bytes, plan.extracted_resume_text),
            ("job_description.txt", request.job_description.strip(), screenshots, plan.extracted_job_description),
        ):
            if images:
                if _image_text_missing(extracted) and not supplied:
                    if name == "job_description.txt":
                        raise ValueError("没有从岗位截图中识别到岗位文字，请上传清晰的岗位介绍截图，或直接粘贴岗位文字后重试")
                    raise ValueError("没有从简历图片中识别到简历文字，请上传清晰的简历图片，或直接粘贴简历文字后重试")
                parts = dict.fromkeys(v.strip() for v in (supplied, extracted) if v.strip())
                archive.write_text(name, "\n\n".join(parts))
        archive.write_json("plan.json", plan)
        archive.write_text("evaluation_criteria.txt", "\n".join(plan.evaluation_criteria))
        if plan.role_summary:
            archive.write_text("role_summary.txt", plan.role_summary)
        archive.update_metadata(
            status="prepared",
            title=plan.role_title or title,
            role_summary=plan.role_summary,
            question_count=len(plan.questions),
            prepared_at=now_iso(),
        )
    except ValueError as exc:
        archive.update_metadata(status="preparation_failed", last_error="准备资料或生成方案未通过校验")
        message = str(exc)
        if screenshots and not request.job_description.strip() and ("结构化" in message or "模型" in message):
            raise ValueError("没有从岗位截图中识别到岗位文字，请上传清晰的岗位介绍截图，或直接粘贴岗位文字后重试") from None
        if resume_image_bytes and not resume_text.strip() and ("结构化" in message or "模型" in message):
            raise ValueError("没有从简历图片中识别到简历文字，请上传清晰的简历图片，或粘贴简历文字后重试") from None
        raise
    except Exception:
        archive.update_metadata(status="preparation_failed", last_error="出题服务请求失败")
        raise RuntimeError("出题服务请求失败，请检查模型配置后重试") from None
    return PrepareInterviewResponse(preparation_id=archive.id, plan=plan)
