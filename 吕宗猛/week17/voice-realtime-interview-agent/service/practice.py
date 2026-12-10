"""Build focused practice sessions and comparable historical score series."""
from models import InterviewPlan, InterviewEvaluationReport, PrepareInterviewResponse
from storage.archive import SessionArchive, list_archives


def prepare_drill(request):
    source = SessionArchive(request.source_session_id)
    with source.exclusive():
        if not source.exists():
            raise ValueError("原面试档案不存在")
        plan = source.read_json("plan.json", model_type=InterviewPlan)
        if not plan:
            raise ValueError("原档案缺少可复用的题目方案")
        indices = request.question_indices
        if indices is None:
            report = source.read_json("report.json", model_type=InterviewEvaluationReport)
            if not report:
                raise ValueError("请先完成终评或选择要练习的题目")
            indices = [i for i, q in enumerate(report.question_results, 1)
                       if q.status in {"partial", "insufficient_evidence", "unanswered"} or
                       (q.score is not None and q.score < 60)]
        if not indices or any(i < 1 or i > len(plan.questions) for i in indices):
            raise ValueError("请选择原方案中的有效题目")
        selected = set(indices)
        questions = [q for i, q in enumerate(plan.questions, 1) if i in selected]
        plan = plan.model_copy(update={"questions": questions})
        clone = source.clone_preparation(plan)
    return PrepareInterviewResponse(preparation_id=clone.id, plan=plan)


def interview_trend(source):
    info = source.read_json("metadata.json", {})
    family = info.get("source_plan_id") or source.id
    title = (info.get("title") or "").strip().casefold()
    series = []
    for row in list_archives(limit=None):
        same_family = (row.get("source_plan_id") or row["session_id"]) == family
        same_title = title not in {"", "模拟面试"} and (row.get("title") or "").strip().casefold() == title
        if not (same_family or same_title):
            continue
        archive = SessionArchive(row["session_id"])
        report = archive.read_json("report.json", model_type=InterviewEvaluationReport)
        if not report or report.insufficient_interview or report.overall_score is None:
            continue
        series.append({"session_id": archive.id, "date": row.get("started_at") or row["created_at"],
                       "overall_score": report.overall_score,
                       "dimensions": {d.dimension: d.score for d in report.dimension_scores if d.score is not None}})
    return sorted(series, key=lambda row: (row["date"], row["session_id"]))
