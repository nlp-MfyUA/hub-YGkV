from agent.post_interview_scoring import _normalize_scores
from agent.post_interview_status import judge_answer_statuses
from models import JEVInterviewQuestion, JEVInterviewState, JEVResponse, JEVResult
from service.report import assemble_interview_report


def test_five_level_scale_and_partial_weight():
    raw = {str(n): {"type": "score", "score": n} for n in range(5)}
    assert [v.score for v in _normalize_scores(raw).values()] == [0, 25, 50, 75, 100]
    result = JEVResult(available=True, scores={"job_match": {"score": 50}, "evidence": {"score": 75}})
    assert assemble_interview_report([], result).overall_score == 62.5


def test_status_batch_size():
    sizes = []
    class Client:
        def request(self, *, state, questions, api_key):
            sizes.append(len(questions))
            return JEVResponse(answers={k: {"type": "choice", "choice": "partial"} for k in questions}), ""
    questions = [JEVInterviewQuestion(index=n, question="测试") for n in range(1, 21)]
    result = judge_answer_statuses(client=Client(), state=JEVInterviewState(), questions=questions, api_key="test")
    assert sorted(sizes) == [4, 16]
    assert len(result.answer_statuses) == 20


def test_all_unanswered_skip_score_stage():
    from agent.post_interview_evaluator import PostInterviewEvaluator

    class Client:
        def request(self, *, questions, **kwargs):
            assert all(q.type == "choice" for q in questions.values())
            return JEVResponse(answers={k: {"type": "choice", "choice": "unanswered"} for k in questions}), ""

    result = PostInterviewEvaluator(client=Client(), api_key="test").evaluate(
        state=JEVInterviewState(), questions=["为什么选择这个方案？"])
    assert result.insufficient_interview and not result.available and not result.scores
