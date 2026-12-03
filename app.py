import re
import math
from collections import Counter
from io import BytesIO
from typing import Dict, List
from xml.sax.saxutils import escape

import streamlit as st
import pymupdf
import plotly.express as px
import plotly.graph_objects as go
from docx import Document
from pypdf import PdfReader
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


STOPWORDS = {
    "about", "after", "again", "also", "and", "are", "because", "been",
    "before", "being", "between", "both", "but", "can", "could", "does",
    "during", "each", "for", "from", "had", "has", "have", "into", "its",
    "more", "most", "not", "often", "only", "other", "our", "over", "same",
    "should", "some", "such", "than", "that", "their", "there", "these",
    "they", "this", "those", "through", "under", "very", "was", "were",
    "which", "with", "would", "your", "you",
}


def split_sentences(text: str) -> List[str]:
    """Return useful sentence-sized pieces from uploaded notes."""
    pieces = re.split(r"(?<=[.!?])\s+|\n+", text.strip())
    return [piece.strip(" -\t") for piece in pieces if len(piece.strip()) > 20]


def extract_text_from_bytes(file_name: str, file_bytes: bytes) -> str:
    """Extract complete plain text from a supported study-note file."""
    file_type = file_name.lower().rsplit(".", 1)[-1]
    if file_type == "txt":
        return file_bytes.decode("utf-8", errors="replace").strip()
    if file_type == "pdf":
        document = pymupdf.open(stream=file_bytes, filetype="pdf")
        if document.needs_pass:
            raise ValueError("This PDF is password-protected. Upload an unlocked copy.")
        text = "\n".join(page.get_text("text") for page in document).strip()
        if not text:
            reader = PdfReader(BytesIO(file_bytes))
            text = "\n".join(page.extract_text() or "" for page in reader.pages).strip()
        return text
    if file_type == "docx":
        document = Document(BytesIO(file_bytes))
        return "\n".join(paragraph.text for paragraph in document.paragraphs).strip()
    return ""


def extract_uploaded_text(uploaded_file) -> str:
    """Extract plain text from a Streamlit uploaded file."""
    return extract_text_from_bytes(uploaded_file.name, uploaded_file.getvalue())


def extract_keywords(text: str, limit: int = 10) -> List[str]:
    words = re.findall(r"[A-Za-z][A-Za-z'-]{3,}", text.lower())
    counts = Counter(word for word in words if word not in STOPWORDS)
    return [word for word, _ in counts.most_common(limit)]


def extract_topics(text: str, limit: int = 5) -> List[str]:
    sentences = split_sentences(text)
    topics = []
    for sentence in sentences:
        words = extract_keywords(sentence, 2)
        if words:
            topic = " ".join(word.title() for word in words)
            if topic not in topics:
                topics.append(topic)
    return topics[:limit]


def make_summary(text: str, sentence_count: int = 3) -> str:
    sentences = split_sentences(text)
    if not sentences:
        return "Add more detailed text to generate a summary."

    keywords = set(extract_keywords(text, 12))
    scored = []
    for index, sentence in enumerate(sentences):
        words = set(re.findall(r"[A-Za-z][A-Za-z'-]{3,}", sentence.lower()))
        score = len(words & keywords) / max(len(words), 1)
        scored.append((score, -index, sentence))
    selected = [item[2] for item in sorted(scored, reverse=True)[:sentence_count]]
    ordered = [sentence for sentence in sentences if sentence in selected]
    return " ".join(ordered)


KNOWN_TOPIC_PHRASES = (
    "machine learning", "supervised learning", "unsupervised learning",
    "reinforcement learning", "linear regression", "classification",
    "clustering", "model evaluation", "overfitting", "underfitting",
)


def is_heading(line: str) -> bool:
    """Detect common PDF/DOCX heading styles without discarding body text."""
    clean = re.sub(r"^\s*(?:\d+(?:\.\d+)*[.)]?\s+|[A-Z][.)]\s+)", "", line).strip()
    words = clean.split()
    if not 1 < len(words) <= 14 or len(clean) > 100:
        return False
    if clean.endswith((".", "!", "?", ":")):
        return False
    uppercase_ratio = sum(character.isupper() for character in clean if character.isalpha())
    letter_count = sum(character.isalpha() for character in clean)
    title_case = all(word[:1].isupper() for word in words if word[:1].isalpha())
    return bool(letter_count and uppercase_ratio / letter_count > .55) or title_case


def extract_topic_sections(text: str) -> List[Dict[str, str]]:
    """Split the complete source into heading-based or topic-based sections."""
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines() if line.strip()]
    parsed: List[Dict[str, str]] = []
    current_title = "Chapter Overview"
    current_lines: List[str] = []
    for line in lines:
        if is_heading(line) and current_lines:
            parsed.append({"title": current_title, "content": " ".join(current_lines)})
            current_title, current_lines = line, []
        else:
            current_lines.append(line)
    if current_lines:
        parsed.append({"title": current_title, "content": " ".join(current_lines)})

    lower_text = text.lower()
    for phrase in KNOWN_TOPIC_PHRASES:
        if phrase not in lower_text:
            continue
        matching = [
            sentence for sentence in split_sentences(text)
            if phrase in sentence.lower()
        ]
        title = phrase.title()
        if not any(item["title"].lower() == title.lower() for item in parsed):
            parsed.append({"title": title, "content": " ".join(matching)})
    return [item for item in parsed if item["content"].strip()]


def unique_sentences(sentences: List[str]) -> List[str]:
    result: List[str] = []
    seen = set()
    for sentence in sentences:
        normalized = re.sub(r"\W+", " ", sentence.lower()).strip()
        if normalized and normalized not in seen:
            seen.add(normalized)
            result.append(sentence.strip())
    return result


def topic_explanation(title: str, content: str) -> Dict[str, object]:
    """Organize source sentences into useful explanation categories."""
    sentences = unique_sentences(split_sentences(content))
    title_words = [word.lower() for word in re.findall(r"[A-Za-z]+", title)]
    relevant = [
        sentence for sentence in sentences
        if any(word in sentence.lower() for word in title_words)
    ] or sentences
    definition = next(
        (sentence for sentence in relevant if re.search(r"\b(is|are|refers to|means|defined as)\b", sentence, re.I)),
        relevant[0] if relevant else "",
    )
    process = [
        sentence for sentence in relevant
        if re.search(r"\b(process|step|works|working|trained|algorithm|calculat|predict|learn)\w*", sentence, re.I)
    ]
    examples = [
        sentence for sentence in relevant
        if re.search(r"\b(example|such as|for instance|e\.g\.|including)\b", sentence, re.I)
    ]
    applications = [
        sentence for sentence in relevant
        if re.search(r"\b(application|applied|used|use|helps|helps to)\b", sentence, re.I)
    ]
    return {
        "title": title,
        "definition": definition,
        "explanation": unique_sentences(relevant),
        "process": unique_sentences(process),
        "examples": unique_sentences(examples),
        "applications": unique_sentences(applications),
        "important_points": unique_sentences(relevant[:5]),
    }


def build_summary_sections(text: str, mode: str = "detailed") -> Dict[str, object]:
    """Build a complete, source-grounded summary without an external AI API."""
    sentences = split_sentences(text)
    if not sentences:
        raise ValueError("The study material does not contain enough readable sentences.")
    sections = extract_topic_sections(text)
    topics = [topic_explanation(item["title"], item["content"]) for item in sections]
    definitions = [
        sentence for sentence in sentences
        if re.search(r"\b(is|are|refers to|means|defined as)\b", sentence, re.I)
    ]
    comparisons = [
        sentence for sentence in sentences
        if re.search(r"\b(whereas|compared with|compared to|versus|vs\.?|difference|unlike)\b", sentence, re.I)
    ]
    formulas = [
        sentence for sentence in text.splitlines()
        if re.search(r"(=|formula|equation|calculate|coefficient|x\s*[\+\-*/])", sentence, re.I)
    ]
    key_takeaways = unique_sentences(
        [topic["important_points"][0] for topic in topics if topic["important_points"]]
    )
    if mode == "quick":
        topics = [
            {**topic, "explanation": topic["important_points"][:2]}
            for topic in topics
        ]
        key_takeaways = key_takeaways[:8]
    return {
        "heading": "AI Notes Summary",
        "mode": mode,
        "chapter_introduction": " ".join(sentences[:min(4, len(sentences))]),
        "topics": topics,
        "definitions": unique_sentences(definitions),
        "comparisons": unique_sentences(comparisons),
        "formulas": unique_sentences(formulas),
        "key_takeaways": key_takeaways,
        "source_words": len(text.split()),
        "source_note": (
            "This summary is generated locally from the complete extracted document. "
            "No paid AI API is configured, so explanations only reorganize statements "
            "present in the source and never invent missing information."
        ),
        "overview": " ".join(key_takeaways[:5]) or "The uploaded material was read, but it contains no summary-ready sentences.",
        "key_points": key_takeaways[:5],
        "explanation": "Each topic below is grounded in matching sentences from the uploaded material.",
    }


def format_summary_text(summary: Dict[str, object]) -> str:
    lines = [
        "AI NOTES SUMMARY",
        "",
        "A. CHAPTER INTRODUCTION",
        str(summary["chapter_introduction"]),
        "",
        "B. TOPIC-WISE DETAILED EXPLANATION",
    ]
    for topic in summary["topics"]:
        lines.extend([f"\n{topic['title']}", f"Definition: {topic['definition']}"])
        lines.extend(f"- {sentence}" for sentence in topic["explanation"])
        if topic["process"]:
            lines.extend(["Working/process:"] + [f"- {sentence}" for sentence in topic["process"]])
        if topic["examples"]:
            lines.extend(["Examples:"] + [f"- {sentence}" for sentence in topic["examples"]])
        if topic["applications"]:
            lines.extend(["Applications:"] + [f"- {sentence}" for sentence in topic["applications"]])
    lines.extend(["", "C. IMPORTANT DEFINITIONS"])
    lines.extend(f"- {item}" for item in summary["definitions"])
    lines.extend(["", "D. COMPARISON TABLE SOURCE EVIDENCE"])
    lines.extend(f"- {item}" for item in summary["comparisons"])
    lines.extend(["", "E. FORMULAS AND EXAMPLES"])
    lines.extend(f"- {item}" for item in summary["formulas"])
    lines.extend(["", "F. KEY TAKEAWAYS"])
    lines.extend(f"- {item}" for item in summary["key_takeaways"])
    return "\n".join(lines)


def create_summary_pdf(summary: Dict[str, object]) -> bytes:
    """Create a local PDF download from the structured summary."""
    buffer = BytesIO()
    document = SimpleDocTemplate(buffer, pagesize=letter, rightMargin=.6 * inch, leftMargin=.6 * inch)
    styles = getSampleStyleSheet()
    story = [Paragraph("AI Notes Summary", styles["Title"])]
    story.append(Spacer(1, 10))
    story.append(Paragraph("<b>A. Chapter Introduction</b>", styles["Heading2"]))
    story.append(Paragraph(escape(str(summary["chapter_introduction"])), styles["BodyText"]))
    for topic in summary["topics"]:
        story.append(Spacer(1, 8))
        story.append(Paragraph(f"<b>{escape(str(topic['title']))}</b>", styles["Heading3"]))
        for sentence in topic["explanation"]:
            story.append(Paragraph(f"• {escape(str(sentence))}", styles["BodyText"]))
    if summary["definitions"]:
        story.append(Paragraph("<b>C. Important Definitions</b>", styles["Heading2"]))
        for item in summary["definitions"]:
            story.append(Paragraph(f"• {escape(str(item))}", styles["BodyText"]))
    if summary["formulas"]:
        story.append(Paragraph("<b>E. Formulas and Examples</b>", styles["Heading2"]))
        for item in summary["formulas"]:
            story.append(Paragraph(f"• {escape(str(item))}", styles["BodyText"]))
    story.append(Paragraph("<b>F. Key Takeaways</b>", styles["Heading2"]))
    for item in summary["key_takeaways"]:
        story.append(Paragraph(f"• {escape(str(item))}", styles["BodyText"]))
    document.build(story)
    return buffer.getvalue()


def _distractors(answer: str, keywords: List[str], sentence: str) -> List[str]:
    candidates = [word.title() for word in keywords if word.lower() != answer.lower()]
    for phrase in re.findall(r"\b[A-Za-z][A-Za-z'-]{3,}\b", sentence):
        candidate = phrase.title()
        if candidate.lower() != answer.lower() and candidate not in candidates:
            candidates.append(candidate)
    candidates.extend(["The main idea", "An unrelated detail", "A supporting example"])
    return candidates


def generate_quiz(text: str, question_count: int = 5) -> List[Dict[str, object]]:
    sentences = split_sentences(text)
    keywords = extract_keywords(text, 20)
    if not sentences or not keywords:
        return []

    questions = []
    for index in range(question_count):
        sentence = sentences[index % len(sentences)]
        sentence_words = re.findall(r"[A-Za-z][A-Za-z'-]{3,}", sentence)
        answer = next(
            (word for word in sentence_words if word.lower() in keywords),
            keywords[index % len(keywords)],
        )
        answer = answer.title()
        pattern = re.compile(rf"\b{re.escape(answer)}\b", re.IGNORECASE)
        question_text = pattern.sub("_____ ", sentence, count=1).strip()
        if question_text == sentence:
            question_text = f"Which term is most closely connected to this note: “{sentence}”?"
        options = [answer]
        for candidate in _distractors(answer, keywords, sentence):
            if candidate not in options:
                options.append(candidate)
            if len(options) == 4:
                break
        questions.append(
            {
                "question": f"According to the uploaded notes, {question_text}",
                "options": options,
                "answer": answer,
            }
        )
    return questions


def configure_page() -> None:
    st.set_page_config(
        page_title="AI-Based Smart Study Assistant",
        page_icon="📘",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    st.markdown(
        """
        <style>
        /* Global application theme */
        :root {
            --background: #F5F7FB;
            --sidebar: #172554;
            --accent: #18A999;
            --text: #17233B;
            --heading: #243B6B;
            --border: #E2E8F0;
            --card: #FFFFFF;
        }
        html, body, .stApp, [data-testid="stAppViewContainer"],
        [data-testid="stMain"], [data-testid="stMainBlockContainer"] {
            background: #F5F7FB !important;
            color: #17233B !important;
        }
        [data-testid="stHeader"] {
            background: #F5F7FB !important;
        }
        [data-testid="stSidebar"],
        [data-testid="stSidebar"] > div:first-child,
        [data-testid="stSidebarContent"] {
            background: #172554 !important;
        }
        [data-testid="stSidebar"] {
            transition: transform .28s ease, width .28s ease !important;
        }
        [data-testid="stSidebarCollapseButton"] button,
        [data-testid="stExpandSidebarButton"] {
            width: 38px !important;
            height: 38px !important;
            border-radius: 10px !important;
            background: #18A999 !important;
            border: 1px solid rgba(255,255,255,.35) !important;
            color: #FFFFFF !important;
            transition: transform .2s ease, background .2s ease !important;
        }
        [data-testid="stSidebarCollapseButton"] button:hover,
        [data-testid="stExpandSidebarButton"]:hover {
            background: #128276 !important;
            transform: scale(1.05);
        }
        [data-testid="stSidebarCollapseButton"] button svg,
        [data-testid="stExpandSidebarButton"] svg {
            display: none !important;
        }
        [data-testid="stSidebarCollapseButton"] button::after {
            content: "✕";
            font-size: 1.15rem;
            font-weight: 700;
        }
        [data-testid="stExpandSidebarButton"]::after {
            content: "☰";
            font-size: 1.35rem;
            font-weight: 700;
        }
        [data-testid="stSidebar"] *,
        [data-testid="stSidebar"] p,
        [data-testid="stSidebar"] span,
        [data-testid="stSidebar"] label {
            color: #FFFFFF !important;
        }
        [data-testid="stSidebar"] .stButton > button,
        [data-testid="stSidebar"] [data-testid="stBaseButton-secondary"],
        [data-testid="stSidebar"] [data-testid="stBaseButton-primary"] {
            width: 100% !important;
            min-height: 2.5rem !important;
            margin: .15rem 0 !important;
            border-radius: 9px !important;
            text-align: left !important;
            color: #FFFFFF !important;
        }
        [data-testid="stSidebar"] [data-testid="stBaseButton-secondary"],
        [data-testid="stSidebar"] .stButton > button[kind="secondary"] {
            background: #172554 !important;
            border: 1px solid rgba(255,255,255,.28) !important;
        }
        [data-testid="stSidebar"] [data-testid="stBaseButton-secondary"]:hover,
        [data-testid="stSidebar"] .stButton > button[kind="secondary"]:hover {
            background: #243B6B !important;
            border-color: #FFFFFF !important;
        }
        [data-testid="stSidebar"] [data-testid="stBaseButton-primary"],
        [data-testid="stSidebar"] .stButton > button[kind="primary"] {
            background: #18A999 !important;
            border: 1px solid #18A999 !important;
            font-weight: 700 !important;
        }
        [data-testid="stSidebarNav"] a {
            color: #FFFFFF !important;
            border-radius: 9px !important;
            margin: .15rem 0 !important;
            padding: .55rem .65rem !important;
        }
        [data-testid="stSidebarNav"] a:hover {
            background: #243B6B !important;
            color: #FFFFFF !important;
        }
        [data-testid="stSidebarNav"] a[aria-current="page"] {
            background: #18A999 !important;
            color: #FFFFFF !important;
            font-weight: 700 !important;
        }
        [data-testid="stMainMenuList"],
        [data-testid="stMainMenuList"] ul[role="option"],
        [data-testid="stMainMenuList"] li {
            background: #FFFFFF !important;
            color: #17233B !important;
        }
        [data-testid="stMainMenuList"] {
            border: 1px solid #E2E8F0 !important;
            border-radius: 12px !important;
            box-shadow: 0 10px 28px rgba(23,37,84,.18) !important;
            padding: 6px !important;
        }
        [data-testid="stMainMenuList"] span,
        [data-testid="stMainMenuList"] li {
            color: #17233B !important;
            font-size: .92rem !important;
        }
        [data-testid="stMainMenuList"] ul[role="option"]:hover,
        [data-testid="stMainMenuList"] ul[role="option"]:hover li {
            background: #E6FFFB !important;
            color: #172554 !important;
        }
        [role="dialog"], [data-baseweb="modal"],
        [role="dialog"] > div, [data-baseweb="modal"] > div {
            background: #FFFFFF !important;
            color: #17233B !important;
            border-color: #E2E8F0 !important;
        }
        [role="dialog"] *, [data-baseweb="modal"] * {
            color: #17233B !important;
        }
        h1, h2, h3, h4, h5, h6,
        .main-title, [data-testid="stMarkdownContainer"] h1,
        [data-testid="stMarkdownContainer"] h2,
        [data-testid="stMarkdownContainer"] h3 {
            color: #243B6B !important;
        }
        p, li, label, .stMarkdown, [data-testid="stMarkdownContainer"] {
            color: #17233B !important;
        }
        .main-title {
            color: #243B6B !important;
            font-size: 2.4rem;
            font-weight: 700;
        }
        .subtitle {
            color: #17233B !important;
            margin-bottom: 1.5rem;
        }
        .card {
            background: #FFFFFF !important;
            border: 1px solid #E2E8F0 !important;
            border-radius: 14px;
            padding: 1.1rem 1.3rem;
            margin-bottom: 1rem;
            box-shadow: 0 4px 14px rgba(36, 59, 107, .10);
        }
        .feature-card-0, .feature-card-1, .feature-card-2, .feature-card-3 {
            border-top: 4px solid #18A999 !important;
        }
        .pill {
            display: inline-block;
            background: #E6FFFB !important;
            color: #137B70 !important;
            border: 1px solid #B9E6DE;
            border-radius: 999px;
            padding: .3rem .7rem;
            margin: .2rem;
        }
        div.stButton > button,
        [data-testid="stFormSubmitButton"] button {
            border-radius: 9px !important;
            border: 1px solid #E2E8F0 !important;
            color: #17233B !important;
        }
        div.stButton > button[kind="primary"],
        div.stButton > [data-testid="stBaseButton-primary"],
        [data-testid="stFormSubmitButton"] button {
            background: #18A999 !important;
            border-color: #18A999 !important;
            color: #FFFFFF !important;
            font-weight: 700 !important;
        }
        div.stButton > button[kind="primary"]:hover,
        div.stButton > [data-testid="stBaseButton-primary"]:hover,
        [data-testid="stFormSubmitButton"] button:hover {
            background: #128276 !important;
            color: #FFFFFF !important;
        }
        input, textarea, [data-baseweb="input"],
        [data-baseweb="textarea"], [data-baseweb="select"] > div,
        [data-testid="stFileUploaderDropzone"] {
            background: #FFFFFF !important;
            color: #17233B !important;
            border-color: #E2E8F0 !important;
        }
        [data-testid="stFileUploaderDropzone"] button {
            background: #18A999 !important;
            color: #FFFFFF !important;
            border-color: #18A999 !important;
        }
        [data-baseweb="tab-list"] {
            border-bottom-color: #E2E8F0 !important;
        }
        [data-baseweb="tab"] {
            color: #17233B !important;
        }
        [aria-selected="true"][data-baseweb="tab"] {
            color: #18A999 !important;
            border-bottom-color: #18A999 !important;
        }
        [data-testid="stMetric"] {
            background: #FFFFFF !important;
            border: 1px solid #E2E8F0 !important;
            border-radius: 12px;
            padding: .8rem;
        }
        .hero-banner {
            display: flex; justify-content: space-between; align-items: center;
            background: linear-gradient(120deg, #243B6B, #172554);
            border-radius: 20px; padding: 2rem 2.2rem; margin-bottom: 1.4rem;
            color: #FFFFFF; box-shadow: 0 12px 30px rgba(36, 59, 107, .18);
        }
        .hero-banner .main-title, .hero-banner .subtitle, .hero-banner .eyebrow {
            color: #FFFFFF !important;
        }
        .eyebrow {
            color: #18A999 !important; font-size: .72rem; font-weight: 800;
            letter-spacing: .12em; margin-bottom: .4rem;
        }
        .hero-illustration {
            position: relative; font-size: 4.5rem; background: rgba(24,169,153,.18);
            border: 1px solid rgba(255,255,255,.25); border-radius: 50%;
            width: 120px; height: 120px; display: grid; place-items: center;
        }
        .hero-illustration span { position: absolute; top: 10px; right: 12px; color: #F59E0B; font-size: 1.4rem; }
        .hero-illustration small { position: absolute; bottom: 8px; right: -25px; color: #FFFFFF; font-size: .68rem; }
        .metric-card {
            display: flex; gap: .9rem; align-items: center; background: #FFFFFF;
            border: 1px solid #E2E8F0; border-radius: 14px; padding: 1rem;
            box-shadow: 0 4px 14px rgba(36, 59, 107, .08); margin-bottom: 1.2rem;
        }
        .metric-icon, .quick-icon { font-size: 1.7rem; }
        .metric-label { color: #64748B; font-size: .8rem; }
        .metric-value { color: #243B6B; font-size: 1.65rem; font-weight: 800; }
        .metric-detail { color: #18A999; font-size: .72rem; }
        .section-title { color: #243B6B; font-size: 1.15rem; font-weight: 800; margin: 1rem 0 .7rem; }
        .quick-card { min-height: 145px; }
        .quick-card h3 { margin: .4rem 0; }
        .empty-chart {
            background: #FFFFFF; border: 1px dashed #CBD5E1; border-radius: 14px;
            text-align: center; padding: 2.4rem 1rem; color: #64748B;
        }
        .page-intro { color: #64748B !important; margin-bottom: 1.2rem; }
        .upload-illustration {
            background: linear-gradient(135deg, #E6FFFB, #EEF2FF); border: 1px solid #C7D2FE;
            border-radius: 18px; padding: 1rem 1.4rem; font-size: 2.4rem; width: fit-content;
            margin-bottom: .8rem;
        }
        .upload-illustration span { color: #F59E0B; font-size: 1.5rem; }
        .file-info, .highlight-sentence {
            background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 10px;
            padding: .8rem 1rem; margin: .6rem 0; box-shadow: 0 3px 10px rgba(36,59,107,.05);
        }
        .file-info { display: flex; justify-content: space-between; gap: 1rem; }
        .file-info span { color: #64748B; }
        .summary-card {
            background: linear-gradient(135deg, #FFFFFF, #EEF2FF); border-left: 5px solid #18A999;
            border-radius: 14px; padding: 1.4rem; margin-bottom: 1rem;
        }
        .summary-card h3 { color: #243B6B; margin: .2rem 0 .6rem; }
        .topic-card {
            background: #FFFFFF; border: 1px solid #E2E8F0; border-top: 4px solid #818CF8;
            border-radius: 12px; padding: 1rem; min-height: 120px;
            box-shadow: 0 4px 12px rgba(36,59,107,.06);
        }
        .topic-card p { color: #64748B !important; font-size: .8rem; }
        .topic-number { color: #F59E0B; font-weight: 800; font-size: .75rem; }
        .page-content { animation: fade-in .25s ease-in; }
        @keyframes fade-in { from { opacity: 0; transform: translateY(4px); } to { opacity: 1; transform: translateY(0); } }
        </style>
        """,
        unsafe_allow_html=True,
    )


def initialize_state() -> None:
    defaults = {
        "notes": "",
        "documents": [],
        "summary": "",
        "summary_sections": {},
        "summary_mode": "detailed",
        "topics": [],
        "keywords": [],
        "quiz": [],
        "quiz_submitted": False,
        "score": None,
        "attempts": [],
    }
    for key, value in defaults.items():
        st.session_state.setdefault(key, value)


def process_notes(text: str, source_name: str = "Pasted notes") -> None:
    st.session_state["notes"] = text.strip()
    st.session_state["documents"].append(
        {"name": source_name, "words": len(text.split())}
    )
    st.session_state["summary_mode"] = "detailed"
    st.session_state["summary_sections"] = build_summary_sections(text, "detailed")
    st.session_state["summary"] = st.session_state["summary_sections"]["overview"]
    st.session_state["topics"] = extract_topics(text)
    st.session_state["keywords"] = extract_keywords(text)
    st.session_state["quiz"] = generate_quiz(text)
    st.session_state["quiz_submitted"] = False


def chart_layout(fig: go.Figure) -> go.Figure:
    fig.update_layout(
        template="plotly_white",
        paper_bgcolor="#FFFFFF",
        plot_bgcolor="#FFFFFF",
        font={"family": "Arial, sans-serif", "size": 14, "color": "#172554"},
        margin={"l": 70, "r": 30, "t": 55, "b": 65},
        title_font={"family": "Arial, sans-serif", "size": 18, "color": "#172554"},
        legend={
            "font": {"size": 13, "color": "#172554"},
            "title": {"font": {"size": 13, "color": "#172554"}},
        },
        hoverlabel={"font": {"size": 13, "color": "#172554"}},
    )
    fig.update_xaxes(
        title_font={"size": 14, "color": "#172554"},
        tickfont={"size": 13, "color": "#243B6B"},
        gridcolor="#E2E8F0",
        zerolinecolor="#E2E8F0",
        linecolor="#E2E8F0",
    )
    fig.update_yaxes(
        title_font={"size": 14, "color": "#172554"},
        tickfont={"size": 13, "color": "#243B6B"},
        gridcolor="#E2E8F0",
        zerolinecolor="#E2E8F0",
        linecolor="#E2E8F0",
    )
    for trace in fig.data:
        trace.textfont = {"size": 13, "color": "#172554"}
        if trace.type == "bar":
            trace.texttemplate = "%{y}"
            trace.textposition = "auto"
        elif trace.type == "pie":
            trace.textinfo = "label+percent"
            trace.textposition = "auto"
    return fig


def render_empty_chart(message: str) -> None:
    st.markdown(
        f'<div class="empty-chart">📊<br><strong>{message}</strong><br>'
        "Complete an activity to see live analytics here.</div>",
        unsafe_allow_html=True,
    )


def render_metric_card(icon: str, label: str, value: str, detail: str) -> None:
    st.markdown(
        f'<div class="metric-card"><div class="metric-icon">{icon}</div>'
        f'<div><div class="metric-label">{label}</div>'
        f'<div class="metric-value">{value}</div><div class="metric-detail">{detail}</div>'
        "</div></div>",
        unsafe_allow_html=True,
    )


def render_dashboard() -> None:
    st.markdown(
        '<div class="hero-banner"><div><div class="eyebrow">YOUR LEARNING COMMAND CENTER</div>'
        '<div class="main-title">Welcome back, learner</div>'
        '<div class="subtitle">Turn study time into measurable progress with focused AI-powered revision.</div>'
        '</div><div class="hero-illustration">🧠<span>✦</span><small>Learn<br>smarter</small></div></div>',
        unsafe_allow_html=True,
    )
    documents = st.session_state["documents"]
    attempts = st.session_state["attempts"]
    average = (
        sum(item["score"] / item["total"] for item in attempts) / len(attempts)
        if attempts else 0
    )
    metric_columns = st.columns(3)
    with metric_columns[0]:
        render_metric_card("📚", "Uploaded documents", str(len(documents)), "Study sources loaded")
    with metric_columns[1]:
        render_metric_card("✅", "Quizzes completed", str(len(attempts)), "Attempts recorded")
    with metric_columns[2]:
        render_metric_card("⚡", "Average quiz score", f"{average:.0%}", "Across all attempts")

    left, right = st.columns(2)
    with left:
        st.markdown('<div class="section-title">Learning activity</div>', unsafe_allow_html=True)
        if documents or attempts:
            activity = px.bar(
                x=["Documents", "Quiz attempts"],
                y=[len(documents), len(attempts)],
                labels={"x": "", "y": "Count"},
                color=["Documents", "Quiz attempts"],
                color_discrete_sequence=["#18A999", "#818CF8"],
            )
            activity.update_layout(title="Learning activity")
            st.plotly_chart(chart_layout(activity), use_container_width=True, config={"displayModeBar": False})
        else:
            render_empty_chart("No learning activity yet")
    with right:
        st.markdown('<div class="section-title">Quiz performance</div>', unsafe_allow_html=True)
        if attempts:
            performance = px.bar(
                x=list(range(1, len(attempts) + 1)),
                y=[item["score"] / item["total"] for item in attempts],
                labels={"x": "Attempt", "y": "Score"},
                color_discrete_sequence=["#F59E0B"],
            )
            performance.update_layout(title="Quiz performance by attempt")
            performance.update_yaxes(range=[0, 1], tickformat=".0%")
            st.plotly_chart(chart_layout(performance), use_container_width=True, config={"displayModeBar": False})
        else:
            render_empty_chart("No quiz scores yet")

    st.markdown('<div class="section-title">Quick access</div>', unsafe_allow_html=True)
    features = [
        ("📤", "Upload material", "Add your next study source."),
        ("📝", "Read your summary", "Review the high-value points."),
        ("🎯", "Explore topics", "See keywords and connections."),
        ("🧠", "Take a quiz", "Practice and track your score."),
    ]
    columns = st.columns(4)
    for column, (icon, title, description) in zip(columns, features):
        with column:
            st.markdown(
                f'<div class="card quick-card"><div class="quick-icon">{icon}</div>'
                f"<h3>{title}</h3><p>{description}</p></div>",
                unsafe_allow_html=True,
            )


def render_upload_page() -> None:
    st.header("📤 Upload Study Material")
    st.markdown(
        '<div class="upload-illustration">📄 <span>+</span> 🧠</div>'
        '<p class="page-intro">Bring your study material into one focused workspace. '
        "Your notes remain available while you explore every page.</p>",
        unsafe_allow_html=True,
    )
    uploaded_file = st.file_uploader(
        "Upload TXT, PDF, or DOCX",
        type=["txt", "pdf", "docx"],
        help="Supported formats: TXT, PDF, and DOCX.",
        key="study_file",
    )
    pasted_notes = st.text_area(
        "Or paste your notes",
        height=180,
        placeholder="Paste your study material here...",
        key="pasted_notes",
    )
    if st.button("✨ Generate study guide", type="primary", use_container_width=True):
        text = pasted_notes.strip()
        if uploaded_file is not None:
            try:
                text = extract_uploaded_text(uploaded_file)
            except Exception as error:
                st.error(f"Could not read this file: {error}")
                return
        if not text:
            st.error("Please upload a readable file or paste some notes first.")
            return
        source_name = uploaded_file.name if uploaded_file is not None else "Pasted notes"
        with st.spinner("Building your study guide..."):
            progress = st.progress(0, text="Reading study material")
            progress.progress(45, text="Extracting key ideas")
            process_notes(text, source_name)
            progress.progress(100, text="Study guide ready")
        st.success("Study guide generated. Explore the pages in the sidebar.")
    if st.session_state["notes"]:
        st.caption(f"Loaded material: {len(st.session_state['notes'])} characters")
        if uploaded_file is not None:
            st.markdown(
                f'<div class="file-info"><strong>📎 {uploaded_file.name}</strong>'
                f"<span>{uploaded_file.size / 1024:.1f} KB · {uploaded_file.type or 'study file'}</span></div>",
                unsafe_allow_html=True,
            )
        with st.expander("Preview current notes"):
            preview = st.session_state["notes"]
            st.text(preview[:3000] + ("..." if len(preview) > 3000 else ""))


def render_summary_page() -> None:
    st.header("📝 AI Notes Summary")
    if not st.session_state["notes"]:
        st.info("Upload or paste study material first.")
        return
    mode_options = {
        "Quick Summary": "quick",
        "Detailed Summary": "detailed",
        "Exam Notes": "exam",
    }
    selected_label = st.selectbox(
        "Summary format",
        list(mode_options),
        index=list(mode_options.values()).index(st.session_state.get("summary_mode", "detailed")),
    )
    selected_mode = mode_options[selected_label]
    regenerate = selected_mode != st.session_state.get("summary_mode", "detailed")
    if st.button("✨ Generate Summary", type="primary", use_container_width=True) or regenerate:
        with st.spinner("Generating a complete topic-wise summary from your study material..."):
            try:
                sections = build_summary_sections(st.session_state["notes"], selected_mode)
            except ValueError as error:
                st.error(str(error))
                return
            st.session_state["summary_sections"] = sections
            st.session_state["summary_mode"] = selected_mode
            st.session_state["summary"] = sections["overview"]
        if not regenerate:
            st.success("Summary generated from the complete extracted document.")
    sections = st.session_state.get("summary_sections", {})
    if not sections or "topics" not in sections:
        st.warning("Click Generate Summary to create a summary from your notes.")
        return
    summary_text = format_summary_text(sections)
    notes_words = len(st.session_state["notes"].split())
    summary_words = len(summary_text.split())
    st.markdown(
        f'<div class="summary-card"><div class="eyebrow">AI-GENERATED REVISION GUIDE</div>'
        f"<h3>{sections['heading']} · {selected_label}</h3><p>{sections['chapter_introduction']}</p>"
        f"<p><strong>How to use it:</strong> {sections['explanation']}</p></div>",
        unsafe_allow_html=True,
    )
    copy_col, download_col = st.columns(2)
    with copy_col:
        st.code(summary_text, language=None)
        if st.button("📋 Copy Summary", use_container_width=True):
            st.info("Use the copy icon on the summary box above to copy the text.")
    with download_col:
        st.download_button(
            "⬇️ Download summary",
            summary_text,
            file_name="study_summary.txt",
            mime="text/plain",
            use_container_width=True,
        )
        st.download_button(
            "📄 Download Summary PDF",
            create_summary_pdf(sections),
            file_name="study_summary.pdf",
            mime="application/pdf",
            use_container_width=True,
        )
    metric_columns = st.columns(3)
    with metric_columns[0]:
        render_metric_card("📄", "Original words", f"{notes_words:,}", "Uploaded notes")
    with metric_columns[1]:
        render_metric_card("✨", "Summary words", f"{summary_words:,}", "Focused revision")
    with metric_columns[2]:
        reduction = 1 - summary_words / max(notes_words, 1)
        render_metric_card("📉", "Word reduction", f"{reduction:.0%}", "Less to revise")
    st.markdown('<div class="section-title">A. Chapter Introduction</div>', unsafe_allow_html=True)
    st.write(sections["chapter_introduction"])
    st.markdown('<div class="section-title">B. Topic-wise Detailed Explanation</div>', unsafe_allow_html=True)
    for topic in sections["topics"]:
        with st.expander(f"📘 {topic['title']}", expanded=selected_mode != "quick"):
            st.markdown("**Definition**")
            st.write(topic["definition"] or "No explicit definition was stated in the source.")
            st.markdown("**Detailed explanation**")
            for sentence in topic["explanation"]:
                st.write(f"- {sentence}")
            for label, key in (
                ("Working or process", "process"),
                ("Examples", "examples"),
                ("Applications", "applications"),
                ("Important points", "important_points"),
            ):
                if topic[key]:
                    st.markdown(f"**{label}**")
                    for sentence in topic[key]:
                        st.write(f"- {sentence}")
    st.markdown('<div class="section-title">C. Important Definitions</div>', unsafe_allow_html=True)
    if sections["definitions"]:
        for definition in sections["definitions"]:
            st.markdown(f'<div class="highlight-sentence">📌 {definition}</div>', unsafe_allow_html=True)
    else:
        st.info("No explicit definition statements were found in the source.")
    st.markdown('<div class="section-title">D. Comparison Tables</div>', unsafe_allow_html=True)
    if sections["comparisons"]:
        st.table({"Source comparison": sections["comparisons"]})
    else:
        st.info("No explicit comparison statements were found in the source.")
    st.markdown('<div class="section-title">E. Formulas and Examples</div>', unsafe_allow_html=True)
    if sections["formulas"]:
        for formula in sections["formulas"]:
            st.code(formula)
    else:
        st.info("No formulas or calculation statements were found in the source.")
    st.markdown('<div class="section-title">F. Key Takeaways</div>', unsafe_allow_html=True)
    for takeaway in sections["key_takeaways"]:
        st.markdown(f'<div class="highlight-sentence">✅ {takeaway}</div>', unsafe_allow_html=True)
    summary_chart = px.bar(
        x=["Original notes", "Summary"],
        y=[notes_words, summary_words],
        labels={"x": "", "y": "Words"},
        color=["Original notes", "Summary"],
        color_discrete_sequence=["#818CF8", "#18A999"],
    )
    summary_chart.update_layout(title="Summary size comparison")
    st.plotly_chart(chart_layout(summary_chart), use_container_width=True, config={"displayModeBar": False})


def render_topics_page() -> None:
    st.header("🎯 Important Topics")
    if not st.session_state["notes"]:
        st.info("Upload or paste study material first.")
        return
    st.markdown('<div class="section-title">Topics from your material</div>', unsafe_allow_html=True)
    topic_columns = st.columns(max(1, min(3, len(st.session_state["topics"]))))
    for index, topic in enumerate(st.session_state["topics"]):
        with topic_columns[index % len(topic_columns)]:
            st.markdown(
                f'<div class="topic-card"><div class="topic-number">0{index + 1}</div>'
                f"<strong>{topic}</strong><p>Key idea detected in your notes</p></div>",
                unsafe_allow_html=True,
            )
    st.markdown('<div class="section-title">Keyword frequency</div>', unsafe_allow_html=True)
    if st.session_state["keywords"]:
        counts = Counter(
            word for word in re.findall(r"[A-Za-z][A-Za-z'-]{3,}", st.session_state["notes"].lower())
            if word in st.session_state["keywords"]
        )
        keyword_chart = px.bar(
            x=list(counts.values()),
            y=list(counts.keys()),
            orientation="h",
            labels={"x": "Frequency", "y": ""},
            color=list(counts.values()),
            color_continuous_scale=["#B8C2FF", "#18A999"],
        )
        keyword_chart.update_layout(title="Most frequent keywords")
        keyword_chart.update_layout(coloraxis_showscale=False)
        st.plotly_chart(chart_layout(keyword_chart), use_container_width=True, config={"displayModeBar": False})
    st.markdown('<div class="section-title">Knowledge map</div>', unsafe_allow_html=True)
    if st.session_state["keywords"]:
        nodes = st.session_state["keywords"][:8]
        angles = [index * 2 * 3.14159 / len(nodes) for index in range(len(nodes))]
        mind_map = go.Figure()
        mind_map.add_trace(go.Scatter(
            x=[0], y=[0], mode="markers+text", text=["Your notes"],
            textposition="middle center", marker={"size": 42, "color": "#243B6B"},
            textfont={"color": "#FFFFFF"},
        ))
        mind_map.add_trace(go.Scatter(
            x=[math.cos(angle) for angle in angles],
            y=[math.sin(angle) for angle in angles],
            mode="markers+text", text=nodes, textposition="top center",
            marker={"size": 24, "color": "#18A999"},
            textfont={"color": "#17233B"},
        ))
        for angle in angles:
            mind_map.add_shape(type="line", x0=0, y0=0, x1=math.cos(angle), y1=math.sin(angle),
                               line={"color": "#CBD5E1", "width": 1})
        mind_map.update_xaxes(visible=False, range=[-1.4, 1.4])
        mind_map.update_yaxes(visible=False, range=[-1.4, 1.4])
        mind_map.update_layout(title="Topic relationship map", showlegend=False)
        st.plotly_chart(chart_layout(mind_map), use_container_width=True, config={"displayModeBar": False})


def render_quiz_page() -> None:
    st.header("🧠 Quiz Generator")
    quiz = st.session_state["quiz"]
    if not quiz:
        st.info("Upload or paste study material first to generate your quiz.")
        return
    st.progress(
        (sum(1 for index in range(len(quiz)) if f"answer_{index}" in st.session_state) / len(quiz)),
        text="Quiz progress",
    )
    st.write("Answer all five questions, then submit to see your score and correct answers.")
    answers = {}
    with st.form("quiz_form"):
        for index, item in enumerate(quiz):
            st.markdown(f"**{index + 1}. {item['question']}**")
            answers[index] = st.radio(
                "Choose one answer:",
                item["options"],
                key=f"answer_{index}",
                label_visibility="collapsed",
            )
        submitted = st.form_submit_button("✅ Submit quiz", use_container_width=True)
    if submitted:
        score = sum(answers[index] == item["answer"] for index, item in enumerate(quiz))
        st.session_state["score"] = score
        st.session_state["quiz_submitted"] = True
        st.session_state["attempts"].append({"score": score, "total": len(quiz)})
    if st.session_state["quiz_submitted"]:
        score = st.session_state["score"]
        st.success(f"You scored {score} out of {len(quiz)} ({score / len(quiz):.0%}).")
        donut = go.Figure(data=[go.Pie(
            labels=["Correct", "Incorrect"],
            values=[score, len(quiz) - score],
            hole=.65,
            marker={"colors": ["#18A999", "#F59E0B"]},
        )])
        donut.update_layout(showlegend=True, height=280, title="Quiz answer breakdown")
        st.plotly_chart(chart_layout(donut), use_container_width=True, config={"displayModeBar": False})
        st.subheader("Answer Review")
        for index, item in enumerate(quiz):
            selected = st.session_state.get(f"answer_{index}", "No answer")
            icon = "✅" if selected == item["answer"] else "❌"
            st.write(f"{icon} **{index + 1}. Correct answer:** {item['answer']} | Your answer: {selected}")


def render_performance_page() -> None:
    st.header("📈 My Performance")
    attempts = st.session_state["attempts"]
    if not attempts:
        st.info("Complete the quiz to see your performance here.")
        return
    total_points = sum(attempt["score"] for attempt in attempts)
    total_questions = sum(attempt["total"] for attempt in attempts)
    average = total_points / total_questions
    metric_columns = st.columns(3)
    with metric_columns[0]:
        render_metric_card("🔁", "Total attempts", str(len(attempts)), "Quiz sessions")
    with metric_columns[1]:
        render_metric_card("🏆", "Best score", f"{max(item['score'] for item in attempts)}/{attempts[0]['total']}", "Personal best")
    with metric_columns[2]:
        render_metric_card("🎯", "Average accuracy", f"{average:.0%}", "Across all quizzes")
    chart_columns = st.columns(2)
    with chart_columns[0]:
        score_chart = px.bar(
            x=list(range(1, len(attempts) + 1)),
            y=[item["score"] / item["total"] for item in attempts],
            labels={"x": "Attempt", "y": "Score"},
            color_discrete_sequence=["#18A999"],
        )
        score_chart.update_layout(title="Score by attempt")
        score_chart.update_yaxes(range=[0, 1], tickformat=".0%")
        st.plotly_chart(chart_layout(score_chart), use_container_width=True, config={"displayModeBar": False})
    with chart_columns[1]:
        line_chart = px.line(
            x=list(range(1, len(attempts) + 1)),
            y=[item["score"] / item["total"] for item in attempts],
            markers=True,
            labels={"x": "Attempt", "y": "Accuracy"},
        )
        line_chart.update_layout(title="Accuracy trend")
        line_chart.update_traces(line={"color": "#818CF8", "width": 3})
        line_chart.update_yaxes(range=[0, 1], tickformat=".0%")
        st.plotly_chart(chart_layout(line_chart), use_container_width=True, config={"displayModeBar": False})
    donut = go.Figure(data=[go.Pie(
        labels=["Correct answers", "Incorrect answers"],
        values=[total_points, total_questions - total_points],
        hole=.65,
        marker={"colors": ["#18A999", "#F59E0B"]},
    )])
    donut.update_layout(showlegend=True, height=300, title="Overall answer accuracy")
    st.plotly_chart(chart_layout(donut), use_container_width=True, config={"displayModeBar": False})
    improvement = (
        attempts[-1]["score"] / attempts[-1]["total"]
        - attempts[0]["score"] / attempts[0]["total"]
    )
    st.info(f"Improvement since first attempt: {improvement:+.0%}")
    st.markdown('<div class="section-title">Attempt history</div>', unsafe_allow_html=True)
    for index, attempt in enumerate(reversed(attempts), start=1):
        st.write(f"Attempt {len(attempts) - index + 1}: **{attempt['score']}/{attempt['total']}** ({attempt['score'] / attempt['total']:.0%})")


def render_about_page() -> None:
    st.header("ℹ️ About Project")
    st.markdown(
        """
        **AI-Based Smart Study Assistant** is a beginner-friendly study companion
        built with Python and Streamlit. It uses local text processing, so it
        requires no paid APIs or API keys.

        **Objectives**
        - Turn study material into a concise revision summary.
        - Identify useful topics and keywords.
        - Create practice MCQs from the learner's own material.
        - Track quiz performance across attempts.
        """
    )


def main() -> None:
    configure_page()
    initialize_state()
    pages = [
        st.Page(render_dashboard, title="Dashboard", icon="🏠", url_path="dashboard"),
        st.Page(render_upload_page, title="Upload Study Material", icon="📤", url_path="upload"),
        st.Page(render_summary_page, title="AI Notes Summary", icon="📝", url_path="summary"),
        st.Page(render_topics_page, title="Important Topics", icon="🎯", url_path="topics"),
        st.Page(render_quiz_page, title="Quiz Generator", icon="🧠", url_path="quiz"),
        st.Page(render_performance_page, title="My Performance", icon="📈", url_path="performance"),
        st.Page(render_about_page, title="About Project", icon="ℹ️", url_path="about"),
    ]
    navigation = st.navigation(pages, position="sidebar")
    with st.sidebar:
        st.markdown("## 📘 Smart Study Assistant")
        st.caption("Your focused learning workspace")
    st.markdown('<div class="page-content">', unsafe_allow_html=True)
    navigation.run()
    st.markdown("</div>", unsafe_allow_html=True)


if __name__ == "__main__":
    main()
