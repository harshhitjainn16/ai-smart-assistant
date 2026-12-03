from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from app import (
    build_summary_sections,
    extract_keywords,
    extract_text_from_bytes,
    extract_topics,
    generate_quiz,
)


BASE_DIR = Path(__file__).resolve().parent

api = FastAPI(title="AI Study Assistant API", version="1.0.0")
api.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@api.get("/")
@api.get("/index.html")
def serve_index() -> FileResponse:
    return FileResponse(BASE_DIR / "index.html")


@api.get("/styles.css")
def serve_styles() -> FileResponse:
    return FileResponse(BASE_DIR / "styles.css", media_type="text/css")


@api.get("/app.js")
def serve_script() -> FileResponse:
    return FileResponse(BASE_DIR / "app.js", media_type="application/javascript")


@api.get("/api/health")
def health() -> Dict[str, str]:
    return {"status": "ok"}


@api.post("/api/analyze")
async def analyze(
    file: Optional[UploadFile] = File(default=None),
    text: str = Form(default=""),
    mode: str = Form(default="detailed"),
) -> Dict[str, Any]:
    source_name = "Pasted notes"
    extracted_text = text.strip()
    if file is not None and file.filename:
        source_name = file.filename or "Uploaded study material"
        file_bytes = await file.read()
        try:
            extracted_text = extract_text_from_bytes(source_name, file_bytes)
        except Exception as error:
            raise HTTPException(status_code=422, detail=f"Could not read the file: {error}") from error
    if not extracted_text:
        raise HTTPException(
            status_code=422,
            detail="No readable study text was found. Use a text-based PDF, DOCX, or TXT file, or paste your notes.",
        )

    summary_mode = mode if mode in ("quick", "detailed", "exam") else "detailed"
    try:
        summary = build_summary_sections(extracted_text, summary_mode)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error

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
    quiz: Any = payload.get("quiz", [])
    answers: Any = payload.get("answers", [])
    if not isinstance(quiz, list) or not isinstance(answers, list) or not quiz or len(answers) != len(quiz):
        raise HTTPException(status_code=422, detail="A complete quiz response is required.")
    results = []
    correct = 0
    for index, question in enumerate(quiz):
        selected = answers[index]
        correct_answer = question.get("answer")
        is_correct = selected == correct_answer
        if is_correct:
            correct += 1
        results.append(
            {
                "question": question.get("question", ""),
                "selected": selected,
                "correct_answer": correct_answer,
                "is_correct": is_correct,
            }
        )
    return {"score": correct, "total": len(quiz), "answers": answers, "results": results}
