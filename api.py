from typing import Any, Dict, List, Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware

from app import (
    build_summary_sections,
    extract_keywords,
    extract_text_from_bytes,
    extract_topics,
    generate_quiz,
)


api = FastAPI(title="AI Study Assistant API", version="1.0.0")
api.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"https?://(localhost|127\.0\.0\.1)(:\d+)?",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@api.get("/api/health")
def health() -> Dict[str, str]:
    return {"status": "ok"}


@api.post("/api/analyze")
async def analyze(
    file: Optional[UploadFile] = File(default=None),
    text: str = Form(default=""),
) -> Dict[str, Any]:
    source_name = "Pasted notes"
    extracted_text = text.strip()
    if file is not None:
        source_name = file.filename or "Uploaded study material"
        file_bytes = await file.read()
        try:
            extracted_text = extract_text_from_bytes(source_name, file_bytes)
        except Exception as error:
            raise HTTPException(status_code=422, detail=f"Could not read the file: {error}") from error
    if not extracted_text:
        raise HTTPException(
            status_code=422,
            detail="No readable study text was found. Use a text-based PDF or paste your notes.",
        )

    summary = build_summary_sections(extracted_text, "detailed")
    return {
        "source_name": source_name,
        "text": extracted_text,
        "word_count": len(extracted_text.split()),
        "summary": summary,
        "topics": extract_topics(extracted_text, limit=10),
        "keywords": extract_keywords(extracted_text, limit=15),
        "quiz": generate_quiz(extracted_text),
    }


@api.post("/api/quiz/score")
def score_quiz(payload: Dict[str, Any]) -> Dict[str, Any]:
    quiz: List[Dict[str, Any]] = payload.get("quiz", [])
    answers: List[str] = payload.get("answers", [])
    if not quiz or len(answers) != len(quiz):
        raise HTTPException(status_code=422, detail="A complete quiz response is required.")
    correct = sum(
        answers[index] == question.get("answer")
        for index, question in enumerate(quiz)
    )
    return {"score": correct, "total": len(quiz), "answers": answers}
