AI-Based Smart Study Assistant

A local, privacy-friendly study companion built with Python, FastAPI, HTML/CSS/JS, and Streamlit. It transforms your study notes (.txt, .pdf, .docx, or pasted text) into structured revision summaries, key topics, keyword frequency insights, practice quizzes, and performance analytics — with zero external AI APIs or API keys required.

Features

Multi-format Input: Upload .txt, .pdf, or .docx files, or paste study notes directly.

Structured AI Notes Summary:

A. Chapter Introduction

B. Topic-wise Detailed Explanation (Definition, Detailed explanation, Working/process, Examples, Applications)

C. Important Definitions

D. Comparison Evidence

E. Formulas & Examples

F. Key Takeaways

Copy to clipboard or export as .txt (and .pdf in the Streamlit app).

Important Topics & Keyword Frequency: Automatically detects key topics and ranks the most frequent terms (plus an interactive knowledge map in Streamlit).

Two-Tier AI Summarizer: Uses Gemini 2.5 Flash when GEMINI_API_KEY is configured (via .streamlit/secrets.toml, .env, or environment variable), with an automatic Local Smart Mode fallback that cleans PDF noise and deduplicates sections.

1-Click Sample Notes: Load built-in Machine Learning study notes instantly for quick demos.

Active Recall Flashcards: Interactive flip-card study mode generated from definitions, topics, and key takeaways.

Practice Quiz Generator: Generates multiple-choice questions from top-ranked concepts across your material, with randomized option ordering, scoring, and per-question answer review.

Performance Tracking: Tracks quiz attempts, best score, average accuracy, and score trends across attempts.

Two UI Options:

FastAPI + Web Frontend (api.py + index.html, styles.css, app.js)

Streamlit App (app.py)

Project Structure

ai-smart-assistant/
├── api.py                      # FastAPI backend + static web frontend server
├── app.py                      # Core text-processing engine & Streamlit web app
├── index.html                  # Web frontend entry page
├── app.js                      # Web frontend logic & API integration
├── styles.css                  # Web frontend styling
├── requirements.txt            # Python dependencies
├── app_streamlit_backup.py     # Earlier Streamlit backup file
├── .gitignore                  # Git ignore rules
└── README.md                   # Project documentation

Setup & Installation

Prerequisites

Python 3.10+ (tested on Python 3.14)

pip

1. Clone the repository

git clone <your-repo-url>
cd ai-smart-assistant

2. (Recommended) Create and activate a virtual environment

Windows (PowerShell):

python -m venv .venv
.\.venv\Scripts\Activate.ps1

macOS / Linux:

python3 -m venv .venv
source .venv/bin/activate

3. Install dependencies

pip install -r requirements.txt

Note on PDF/DOCX parsing: app.py supports PyMuPDF, pypdf, pdfplumber, and pypdfium2 for PDFs, and python-docx (with a built-in XML fallback) for .docx files. If PyMuPDF does not have a prebuilt wheel for your Python version, the app automatically falls back to pypdf / pdfplumber / pypdfium2.

How to Run

Option 1: FastAPI Backend + Web Interface (Recommended)

Start the FastAPI server (which serves both the API and the web frontend):

python -m uvicorn api:api --host 127.0.0.1 --port 8000

Then open your browser at:

Web App: http://127.0.0.1:8000

API Docs (Swagger UI): http://127.0.0.1:8000/docs

(If you prefer opening index.html with VS Code Live Server, keep the FastAPI server running on port 8000 and the frontend will connect to it automatically.)

Option 2: Streamlit App

python -m streamlit run app.py

Streamlit will open automatically in your browser (usually at http://localhost:8501).

API Endpoints (api.py)

Method

Endpoint

Description

GET

/

Serves the web frontend (index.html)

GET

/api/health

Health check ({"status": "ok"})

POST

/api/analyze

Accepts file (.txt, .pdf, .docx) or text (and optional mode: detailed, quick, exam) and returns summary, topics, keywords, and quiz

POST

/api/quiz/score

Scores submitted quiz answers and returns score, total, and per-question results

Troubleshooting

Scanned / Image-only PDFs: Only text-based PDFs are supported. If a PDF contains scanned images without selectable text, paste the text directly or convert it with OCR first.

Password-protected PDFs: Unlock the PDF before uploading.

Port already in use: Run Uvicorn on another port (for example --port 8001); when opened via http://127.0.0.1:8001, the web UI automatically uses the matching origin.

Optional: Enable Gemini AI Rewriting

The app works 100% locally with zero setup. To enable AI-rewritten summaries and conceptual quizzes via Gemini:

Create a free key at Google AI Studio.

Add it to .streamlit/secrets.toml (and add .streamlit/secrets.toml to .gitignore):

GEMINI_API_KEY = "your_api_key_here"

(Alternatively, set GEMINI_API_KEY in a .env file or terminal environment variable.)

Running Tests

python -m unittest discover -s tests

(Or python -m unittest test_app.py if test_app.py is in the project root.)  