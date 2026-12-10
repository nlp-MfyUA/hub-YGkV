"""Incremental JEV evaluation, isolated from the realtime audio threads."""
import logging
import threading
import time

from agent.base.jev_client import JEVClient
from agent.post_interview_evaluator import normalize_questions
from agent.post_interview_scoring import score_interview
from agent.post_interview_status import judge_answer_statuses
from config import JEV_MODEL, JEV_URL, jev_api_key
from models import JEVInterviewState


class LiveEvaluationWorker:
    def __init__(self, config, publish, *, client=None, api_key=None, interval=4):
        self.questions = normalize_questions(config.questions)
        self.context = JEVInterviewState(job_description=config.topic, candidate_resume=config.resume,
                                         evaluation_criteria=config.evaluation_criteria, domain_terms=config.domain_terms)
        self.client = client or JEVClient(url=JEV_URL, model=JEV_MODEL, retries=0, timeout=8)
        self.key = jev_api_key() if api_key is None else api_key
        self.publish = publish
        self.interval = interval
        self.condition = threading.Condition()
        self.pending = None
        self.thread = None
        self.stopped = False
        self.statuses = {}
        self.scores = {}
        self.last_notice = ""

    def submit(self, snapshot):
        if not self.key or not self.questions or not snapshot:
            return
        if sum(ch.isalnum() for ch in snapshot[-1]["text"]) < 15:
            return
        with self.condition:
            if self.stopped:
                return
            self.pending = snapshot
            if self.thread is None:
                self.thread = threading.Thread(target=self._run, name="live-jev", daemon=True)
                self.thread.start()
            self.condition.notify()

    def stop(self):
        with self.condition:
            self.stopped = True
            self.pending = None
            self.condition.notify_all()

    def _run(self):
        next_at = 0
        while True:
            with self.condition:
                while not self.stopped:
                    remaining = next_at - time.monotonic()
                    if self.pending is not None and remaining <= 0:
                        break
                    self.condition.wait(remaining if self.pending is not None else None)
                if self.stopped:
                    return
                snapshot, self.pending = self.pending, None
            next_at = time.monotonic() + self.interval
            try:
                event = self._evaluate(snapshot)
                with self.condition:
                    if not self.stopped and event:
                        self.publish(event)
            except Exception:
                logging.getLogger(__name__).exception("盘中评估未完成")

    def _evaluate(self, snapshot):
        state = JEVInterviewState.model_validate({**self.context.model_dump(), "transcript": snapshot})
        open_questions = [q for q in self.questions if self.statuses.get(f"q{q.index}") != "answered"
                          or f"q{q.index}" not in self.scores]
        if not open_questions:
            return None
        changed = []
        errors = []
        for start in range(0, len(open_questions), 16):
            if self.stopped:
                return None
            batch = open_questions[start:start + 16]
            stage = judge_answer_statuses(client=self.client, state=state, questions=batch, api_key=self.key)
            errors.extend(stage.errors)
            to_score = []
            for q in batch:
                key = f"q{q.index}"
                item = stage.answer_statuses.get(key)
                if item is None:
                    continue
                previous = self.statuses.get(key)
                self.statuses[key] = item.status
                if previous != item.status:
                    changed.append(key)
                    self.scores.pop(key, None)
                if item.status in {"partial", "answered", "insufficient_evidence"} and key not in self.scores:
                    to_score.append(q)
            if to_score and not self.stopped:
                stage_scores = score_interview(client=self.client, state=state, questions=to_score,
                                               statuses=stage.answer_statuses, api_key=self.key, include_dimensions=False)
                errors.extend(stage_scores.errors)
                self.scores.update({k: v.score for k, v in stage_scores.scores.items()})
                changed.extend(stage_scores.scores)
        notice = "本轮部分进度暂不可用，将在后续作答和终评时重新判断。" if errors else ""
        if not changed and notice == self.last_notice:
            return None
        self.last_notice = notice
        return {"notice": notice, "covered_count": sum(s != "not_asked" for s in self.statuses.values()),
                "total_count": len(self.questions), "question_statuses": dict(self.statuses),
                "provisional_scores": dict(self.scores), "updated_keys": list(dict.fromkeys(changed))}
