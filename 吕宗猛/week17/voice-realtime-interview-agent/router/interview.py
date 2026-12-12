"""FastAPI routes for interview preparation and final evaluation."""
from fastapi import APIRouter

from models import (
    EvaluateInterviewRequest,
    EvaluateInterviewResponse,
    ParseDocumentRequest,
    ParseDocumentResponse,
    PrepareInterviewRequest,
    PrepareInterviewResponse,
)
from models.http import DrillRequest
from service.practice import prepare_drill
from service.advice import generate_advice
from service.documents import parse_document
from service.evaluation import evaluate_interview
from service.preparation import prepare_interview


router = APIRouter()


@router.post("/document", response_model=ParseDocumentResponse)
def document(payload: ParseDocumentRequest):
    return parse_document(payload)


@router.post("/prepare", response_model=PrepareInterviewResponse)
def prepare(payload: PrepareInterviewRequest):
    return prepare_interview(payload)


@router.post("/extract", response_model=EvaluateInterviewResponse)
def extract_answers(payload: EvaluateInterviewRequest):
    return evaluate_interview(payload)


@router.post("/advice")
def advice(payload: EvaluateInterviewRequest):
    return generate_advice(payload)


@router.post("/prepare/drill", response_model=PrepareInterviewResponse)
def drill(payload: DrillRequest):
    return prepare_drill(payload)
