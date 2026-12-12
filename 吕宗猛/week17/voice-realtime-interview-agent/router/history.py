"""FastAPI routes for browsing local interview archives."""
import json
import mimetypes
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response, FileResponse
from starlette.concurrency import run_in_threadpool

from models import InterviewEvaluationReport
from storage.archive import list_archives
from service.practice import interview_trend

from .dependencies import archive_or_404


router = APIRouter()


@router.get("/history")
def history_list(q: str = "", status: str = ""):
    term = q.strip().casefold()
    items = [row for row in list_archives(limit=None) if (not status or row.get("status") == status)
             and term in (row.get("title") or "").casefold()]
    return {"ok": True, "items": items}


@router.get("/history/{session_id}/file")
def history_file(session_id: str, name: str = Query(default="")):
    archive = archive_or_404(session_id, "file not found")
    try:
        with archive.exclusive():
            if name == "advice.json":
                report = archive.read_json("report.json", model_type=InterviewEvaluationReport)
                advice = archive.current_advice(report)
                if advice is None:
                    raise FileNotFoundError(name)
                content = json.dumps(advice, ensure_ascii=False, indent=2).encode("utf-8")
            else:
                content = archive.read_file(name)
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=404, detail="file not found") from exc
    content_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
    return Response(
        content=content,
        media_type=content_type,
        headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote(name)},
    )


@router.get("/history/{session_id}")
def history_detail(session_id: str):
    archive = archive_or_404(session_id)
    with archive.exclusive():
        if not archive.exists():
            raise HTTPException(404, detail="面试归档已移除")
        return {"ok": True, **archive.detail()}


@router.get("/history/{session_id}/trend")
def trend(session_id: str):
    return {"ok": True, "items": interview_trend(archive_or_404(session_id))}


@router.delete("/history/{session_id}")
def remove_history(session_id: str):
    archive = archive_or_404(session_id)
    try:
        archive.move_to_trash()
    except FileNotFoundError:
        raise HTTPException(404, detail="面试归档已移除")
    return {"ok": True, "notice": "已移入归档目录的 .trash，可从中恢复"}


@router.post("/history/{session_id}/audio")
async def save_recording(session_id: str, request: Request):
    archive = archive_or_404(session_id)
    if request.headers.get("content-type", "").split(";")[0].lower() != "audio/webm":
        raise HTTPException(415, detail="需要 WebM 音频")
    audio = await request.body()
    if not audio.startswith(bytes.fromhex("1a45dfa3")):
        raise ValueError("WebM 录音格式无效")

    def save():
        with archive.exclusive():
            if not archive.exists():
                raise HTTPException(404, detail="面试归档已移除")
            config = archive.read_json("session_config.json", {})
            if not config.get("record_audio"):
                raise HTTPException(403, detail="本场面试未开启录音")
            archive.write_bytes("candidate_audio.webm", audio)
    await run_in_threadpool(save)
    return {"ok": True}


@router.get("/history/{session_id}/audio")
def playback(session_id: str):
    archive = archive_or_404(session_id)
    path = archive.path / "candidate_audio.webm"
    if not path.is_file() or path.resolve().parent != archive.path.resolve():
        raise HTTPException(404, detail="本场没有录音")
    return FileResponse(path, media_type="audio/webm", headers={"Cache-Control": "private, no-store"})
