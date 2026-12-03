import json
import math
import os
import random
import re
import urllib.error
import urllib.request
import zipfile
from collections import Counter
from io import BytesIO
from pathlib import Path
from typing import Dict, List
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

import streamlit as st

try:
    import pymupdf
except ImportError:
    pymupdf = None

try:
    from pypdf import PdfReader
except ImportError:
    PdfReader = None

try:
    import pdfplumber
except ImportError:
    pdfplumber = None

try:
    import pypdfium2
except ImportError:
    pypdfium2 = None

try:
    from docx import Document
except ImportError:
    Document = None


STOPWORDS = {
    "about", "above", "after", "again", "against", "all", "also", "among", "and",
    "any", "are", "because", "been", "before", "being", "below", "between", "both",
    "but", "can", "could", "does", "doing", "down", "during", "each", "either",
    "even", "every", "few", "for", "from", "further", "had", "has", "have",
    "having", "here", "how", "however", "into", "its", "itself", "just", "like",
    "made", "make", "many", "may", "might", "more", "most", "much", "must",
    "need", "not", "now", "often", "only", "other", "our", "out", "over", "own",
    "same", "should", "since", "some", "such", "than", "that", "the", "their",
    "them", "then", "there", "these", "they", "this", "those", "through", "thus",
    "under", "until", "used", "using", "very", "was", "well", "were", "what",
    "when", "where", "which", "while", "who", "why", "will", "with", "within",
    "without", "would", "your", "you",
}


_BULLET_PREFIX_RE = re.compile(r"^\s*(?:[•●▪◦‣\-–—*]|\d+[.)]|[a-zA-Z][.)])\s+")


def _normalize_note_lines(text: str) -> List[str]:
    """Normalize PDF/DOCX line breaks by joining soft-wrapped lines while keeping headings and bullets."""
    raw_lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines()]
    merged: List[str] = []
    for line in raw_lines:
        if not line:
            if merged and merged[-1] != "":
                merged.append("")
            continue
        is_bullet = bool(_BULLET_PREFIX_RE.match(line))
        clean_line = _BULLET_PREFIX_RE.sub("", line).strip() if is_bullet else line
        if (
            merged
            and merged[-1] != ""
            and not is_bullet
            and not is_heading(merged[-1])
            and not is_heading(clean_line)
            and not merged[-1].endswith((".", "!", "?", ":"))
        ):
            merged[-1] = f"{merged[-1]} {clean_line}"
        else:
            merged.append(clean_line)
    return [line for line in merged if line]


def split_sentences(text: str) -> List[str]:
    """Return clean, readable sentence-sized statements from uploaded notes."""
    normalized = "\n".join(_normalize_note_lines(text))
    pieces = [
        _BULLET_PREFIX_RE.sub("", piece).strip(" -\t•●▪◦")
        for piece in re.split(r"(?<=[.!?])\s+|\n+", normalized.strip())
    ]
    long_pieces = [piece for piece in pieces if len(piece) > 20]
    if long_pieces:
        return long_pieces
    return [piece for piece in pieces if len(piece) > 8 and len(piece.split()) >= 2]


def _decode_text_bytes(file_bytes: bytes) -> str:
    """Decode plain text bytes handling UTF-16 and UTF-8 BOMs cleanly."""
    if file_bytes.startswith((b"\xff\xfe", b"\xfe\xff")):
        return file_bytes.decode("utf-16", errors="replace").strip()
    return file_bytes.decode("utf-8-sig", errors="replace").strip()


def _extract_pdf_text(file_bytes: bytes) -> str:
    """Extract text from PDF bytes using available PDF backends."""
    has_backend = any((pymupdf, PdfReader, pdfplumber, pypdfium2))
    if not has_backend:
        raise RuntimeError(
            "PDF reading requires PyMuPDF, pypdf, pdfplumber, or pypdfium2. "
            "Install dependencies with: pip install -r requirements.txt"
        )

    last_error = None

    if pymupdf is not None:
        try:
            with pymupdf.open(stream=file_bytes, filetype="pdf") as document:
                if document.needs_pass:
                    raise ValueError("This PDF is password-protected. Upload an unlocked copy.")
                text = "\n".join(page.get_text("text") for page in document).strip()
                if text:
                    return text
        except ValueError:
            raise
        except Exception as error:
            last_error = error

    if PdfReader is not None:
        try:
            reader = PdfReader(BytesIO(file_bytes))
            if getattr(reader, "is_encrypted", False):
                raise ValueError("This PDF is password-protected. Upload an unlocked copy.")
            text = "\n".join(page.extract_text() or "" for page in reader.pages).strip()
            if text:
                return text
        except ValueError:
            raise
        except Exception as error:
            last_error = error

    if pdfplumber is not None:
        try:
            with pdfplumber.open(BytesIO(file_bytes)) as pdf:
                text = "\n".join((page.extract_text() or "") for page in pdf.pages).strip()
                if text:
                    return text
        except Exception as error:
            if "password" in str(error).lower() or "encrypt" in str(error).lower():
                raise ValueError("This PDF is password-protected. Upload an unlocked copy.") from error
            last_error = error

    if pypdfium2 is not None:
        pdf = None
        try:
            pdf = pypdfium2.PdfDocument(file_bytes)
            pages_text = []
            for page in pdf:
                textpage = page.get_textpage()
                try:
                    pages_text.append(textpage.get_text_range() or "")
                finally:
                    textpage.close()
                page.close()
            text = "\n".join(pages_text).strip()
            if text:
                return text
        except Exception as error:
            if "password" in str(error).lower():
                raise ValueError("This PDF is password-protected. Upload an unlocked copy.") from error
            last_error = error
        finally:
            if pdf is not None:
                pdf.close()

    if last_error is not None:
        raise ValueError(f"Could not extract readable text from this PDF ({last_error}).")
    return ""


def _extract_docx_text(file_bytes: bytes) -> str:
    """Extract text from DOCX bytes using python-docx or built-in XML fallback."""
    if Document is not None:
        document = Document(BytesIO(file_bytes))
        parts = [paragraph.text for paragraph in document.paragraphs if paragraph.text.strip()]
        for table in document.tables:
            for row in table.rows:
                row_text = " | ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
                if row_text:
                    parts.append(row_text)
        return "\n".join(parts).strip()

    with zipfile.ZipFile(BytesIO(file_bytes)) as archive:
        if "word/document.xml" not in archive.namelist():
            raise ValueError("Invalid DOCX file: word/document.xml was not found.")
        xml_bytes = archive.read("word/document.xml")
    root = ET.fromstring(xml_bytes)
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    paragraphs = []
    for paragraph in root.findall(".//w:p", ns):
        texts = [node.text for node in paragraph.findall(".//w:t", ns) if node.text]
        if texts:
            paragraphs.append("".join(texts).strip())
    return "\n".join(p for p in paragraphs if p).strip()


def _extract_doc_text(file_bytes: bytes) -> str:
    """Extract text from legacy .doc files (ZIP/DOCX, RTF, HTML, or printable text fallback)."""
    if file_bytes.startswith(b"PK"):
        return _extract_docx_text(file_bytes)
    stripped = file_bytes.lstrip()
    if stripped.startswith(b"{\\rtf"):
        text = _decode_text_bytes(file_bytes)
        text = re.sub(r"\\par[d]?\b", "\n", text)
        text = re.sub(r"\\'[0-9a-fA-F]{2}", " ", text)
        text = re.sub(r"\\[a-zA-Z]+-?\d* ?", "", text)
        text = re.sub(r"[{}]", "", text)
        return re.sub(r"\n{3,}", "\n\n", text).strip()
    if stripped[:256].lower().startswith((b"<html", b"<!doctype html", b"<?xml")):
        text = _decode_text_bytes(file_bytes)
        text = re.sub(r"<[^>]+>", " ", text)
        return re.sub(r"\s+", " ", text).strip()
    # Best-effort extraction of readable runs from legacy binary .doc files
    utf16_chunks = re.findall(rb"(?:[\x20-\x7e]\x00){8,}", file_bytes)
    if utf16_chunks:
        text = "\n".join(chunk.decode("utf-16-le", errors="ignore").strip() for chunk in utf16_chunks)
        if len(text.split()) >= 10:
            return text.strip()
    ascii_chunks = re.findall(rb"[\x20-\x7e\r\n\t]{20,}", file_bytes)
    filtered = [
        chunk.decode("latin-1", errors="ignore").strip()
        for chunk in ascii_chunks
        if not any(tag in chunk for tag in (b"Microsoft", b"Root Entry", b"WordDocument", b"Normal.dotm"))
    ]
    if filtered:
        candidate = "\n".join(filtered).strip()
        if len(candidate.split()) >= 10:
            return candidate
    raise ValueError(
        "Legacy binary .doc files cannot be reliably parsed. Please save the file as .docx or .pdf and upload again."
    )


def extract_text_from_bytes(file_name: str, file_bytes: bytes) -> str:
    """Extract complete plain text from a supported study-note file."""
    if "." not in file_name:
        raise ValueError("File must have an extension (.txt, .md, .pdf, .docx, or .doc).")
    file_type = file_name.lower().rsplit(".", 1)[-1]
    if file_type in ("txt", "md"):
        return _decode_text_bytes(file_bytes)
    if file_type == "pdf":
        return _extract_pdf_text(file_bytes)
    if file_type == "docx":
        return _extract_docx_text(file_bytes)
    if file_type == "doc":
        return _extract_doc_text(file_bytes)
    raise ValueError(f"Unsupported file format '.{file_type}'. Please upload a TXT, MD, PDF, DOCX, or DOC file.")


def extract_uploaded_text(uploaded_file) -> str:
    """Extract plain text from a Streamlit uploaded file."""
    return extract_text_from_bytes(uploaded_file.name, uploaded_file.getvalue())


def extract_keywords(text: str, limit: int = 10) -> List[str]:
    words = re.findall(r"[A-Za-z][A-Za-z'-]{3,}", text.lower())
    counts = Counter(word for word in words if word not in STOPWORDS)
    return [word for word, _ in counts.most_common(limit)]


def _clean_heading_title(line: str) -> str:
    """Format a detected heading line cleanly."""
    clean = re.sub(r"^\s*#+\s*", "", line).strip()
    return clean.rstrip(":").strip()


def extract_topics(text: str, limit: int = 8) -> List[str]:
    topics: List[str] = []
    for section in extract_topic_sections(text):
        title = _clean_heading_title(section["title"])
        if title and title.lower() != "chapter overview" and title not in topics:
            topics.append(title)
        if len(topics) >= limit:
            return topics[:limit]

    sentences = split_sentences(text)
    for sentence in sentences:
        words = extract_keywords(sentence, 2)
        if words:
            topic = " ".join(word.title() for word in words)
            if topic not in topics:
                topics.append(topic)
        if len(topics) >= limit:
            break
    return topics[:limit]


def _score_sentences(sentences: List[str], keywords: List[str]) -> List[tuple]:
    """Rank sentences from the source notes by keyword relevance and informational cues."""
    keyword_weights = {word: max(1, len(keywords) - idx) for idx, word in enumerate(keywords)}
    cue_re = re.compile(
        r"\b(is|are|refers to|means|defined as|important|key|mainly|provides|enables|used to|helps|difference|whereas|example|such as|because|therefore)\b",
        re.I,
    )
    ranked = []
    for index, sentence in enumerate(sentences):
        words = set(re.findall(r"[A-Za-z][A-Za-z'-]{3,}", sentence.lower()))
        if len(words) < 3:
            continue
        kw_score = sum(keyword_weights.get(w, 0) for w in words) / math.sqrt(len(words))
        cue_bonus = 2.0 if cue_re.search(sentence) else 0.0
        length_bonus = 1.0 if 7 <= len(sentence.split()) <= 32 else 0.0
        ranked.append((kw_score + cue_bonus + length_bonus, -index, index, sentence))
    ranked.sort(reverse=True)
    return ranked


def make_summary(text: str, sentence_count: int = 3) -> str:
    sentences = split_sentences(text)
    if not sentences:
        return "Add more detailed text to generate a summary."

    keywords = extract_keywords(text, 15)
    ranked = _score_sentences(sentences, keywords)
    chosen_indices = sorted(item[2] for item in ranked[:sentence_count])
    if not chosen_indices:
        return " ".join(sentences[:sentence_count])
    return " ".join(sentences[idx] for idx in chosen_indices)


KNOWN_TOPIC_PHRASES = (
    "machine learning", "supervised learning", "unsupervised learning",
    "reinforcement learning", "linear regression", "classification",
    "clustering", "model evaluation", "overfitting", "underfitting",
)


HEADING_MINOR_WORDS = {
    "a", "an", "and", "as", "at", "by", "for", "in", "of", "on", "or", "the", "to", "vs", "with",
}


def is_heading(line: str) -> bool:
    """Detect common PDF/DOCX/Markdown heading styles without discarding body text."""
    stripped = line.strip()
    if stripped.startswith("#"):
        clean_md = stripped.lstrip("#").strip()
        return 1 <= len(clean_md.split()) <= 12 and len(clean_md) <= 100
    clean = re.sub(r"^\s*(?:\d+(?:\.\d+)*[.)]?\s+|[A-Z][.)]\s+)", "", stripped).strip()
    words = clean.split()
    if clean.endswith(":") and 1 <= len(words) <= 8 and len(clean) <= 80:
        return True
    if not 1 < len(words) <= 10 or len(clean) > 90:
        return False
    if clean.endswith((".", "!", "?", ",", ";")):
        return False
    uppercase_ratio = sum(character.isupper() for character in clean if character.isalpha())
    letter_count = sum(character.isalpha() for character in clean)
    alpha_words = [word for word in words if any(ch.isalpha() for ch in word)]
    title_case = bool(alpha_words) and alpha_words[0][:1].isupper() and all(
        word[:1].isupper() or word.lower() in HEADING_MINOR_WORDS
        for word in alpha_words
    )
    return bool(letter_count and uppercase_ratio / letter_count > .60) or title_case


def _clean_extracted_text(text: str) -> str:
    """Remove common PDF/DOCX artifacts like hyphenated wraps, page numbers, and citation noise."""
    cleaned = re.sub(r"([A-Za-z])-\s*\n\s*([A-Za-z])", r"\1\2", text)
    lines = []
    for raw_line in cleaned.splitlines():
        line = raw_line.strip()
        if not line:
            lines.append("")
            continue
        if re.match(r"^(?:page\s+)?\d+(?:\s*/\s*\d+)?$", line, re.I):
            continue
        if re.match(r"^https?://\S+$", line, re.I):
            continue
        lines.append(line)
    return "\n".join(lines)


def _condense_sentence(sentence: str) -> str:
    """Turn a raw textbook sentence into a cleaner, concise study bullet."""
    s = re.sub(r"\s+", " ", sentence).strip()
    s = re.sub(r"\s*\[[\d,\s-]+\]", "", s)
    s = re.sub(
        r"^(?:however|therefore|moreover|furthermore|additionally|in addition|as a result|"
        r"in other words|it is important to note that|note that|for instance|for example),?\s+",
        "",
        s,
        flags=re.I,
    )
    if s and s[0].islower():
        s = s[0].upper() + s[1:]
    return s.strip()


def _norm_key(sentence: str) -> str:
    return re.sub(r"\W+", " ", sentence.lower()).strip()


def extract_topic_sections(text: str) -> List[Dict[str, str]]:
    """Split the complete source into heading-based or paragraph-based sections."""
    cleaned = _clean_extracted_text(text)
    lines = _normalize_note_lines(cleaned)
    parsed: List[Dict[str, str]] = []
    current_title = "Core Concepts"
    current_lines: List[str] = []
    for line in lines:
        if is_heading(line):
            if current_lines:
                parsed.append({"title": _clean_heading_title(current_title), "content": " ".join(current_lines)})
                current_lines = []
            current_title = _clean_heading_title(line)
        else:
            current_lines.append(line)
    if current_lines:
        parsed.append({"title": _clean_heading_title(current_title), "content": " ".join(current_lines)})

    # If the entire document collapsed into one large section, chunk by paragraphs/sentences
    if len(parsed) == 1 and len(parsed[0]["content"].split()) > 160:
        all_sents = split_sentences(parsed[0]["content"])
        if len(all_sents) >= 6:
            chunk_size = max(3, math.ceil(len(all_sents) / 4))
            chunked: List[Dict[str, str]] = []
            for idx in range(0, len(all_sents), chunk_size):
                chunk_sents = all_sents[idx:idx + chunk_size]
                chunk_text = " ".join(chunk_sents)
                kw = extract_keywords(chunk_text, 2)
                chunk_title = " & ".join(w.title() for w in kw) if kw else f"Section {len(chunked) + 1}"
                chunked.append({"title": chunk_title, "content": chunk_text})
            return chunked
    return [item for item in parsed if item["content"].strip()]


def unique_sentences(sentences: List[str]) -> List[str]:
    result: List[str] = []
    seen = set()
    for sentence in sentences:
        normalized = _norm_key(sentence)
        if normalized and normalized not in seen:
            seen.add(normalized)
            result.append(sentence.strip())
    return result


def _is_definition_sentence(sentence: str) -> bool:
    """Identify genuine definition statements without matching generic prose."""
    if re.match(r"^(?:formula|equation|note|example|http)\b", sentence, re.I):
        return False
    if re.match(r"^[A-Za-z0-9][A-Za-z0-9\s\-/()]{1,42}:\s+\S+", sentence):
        return True
    return bool(
        re.match(
            r"^[A-Za-z0-9][A-Za-z0-9\s\-/()]{1,45}\s+(?:is defined as|refers to|stands for|means)\b",
            sentence,
            re.I,
        )
    )


def _format_definition(sentence: str) -> str:
    """Format a definition as 'Term — explanation' when possible."""
    s = _condense_sentence(sentence)
    colon_match = re.match(r"^([A-Za-z0-9][A-Za-z0-9\s\-/()]{1,42}):\s+(.+)$", s)
    if colon_match:
        return f"{colon_match.group(1).strip()} — {colon_match.group(2).strip()}"
    verb_match = re.match(
        r"^([A-Za-z0-9][A-Za-z0-9\s\-/()]{1,45})\s+(is defined as|refers to|stands for|means)\s+(.+)$",
        s,
        re.I,
    )
    if verb_match:
        return f"{verb_match.group(1).strip()} — {verb_match.group(2).lower()} {verb_match.group(3).strip()}"
    return s


def _extract_formulas(text: str) -> List[str]:
    """Extract genuine mathematical/scientific formulas while ignoring URLs and code."""
    formulas: List[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or len(line) > 120:
            continue
        if "http://" in line or "https://" in line or "==" in line or "{" in line or ";" in line:
            continue
        is_explicit = bool(re.match(r"^(?:formula|equation)\s*:", line, re.I))
        has_math_eq = bool(
            re.search(r"\b[A-Za-z][A-Za-z0-9_]{0,12}\s*=\s*[A-Za-z0-9(\[\-]", line)
            and re.search(r"[+\-*/^×÷∑√]", line)
        )
        if is_explicit or has_math_eq:
            formulas.append(line)
    return unique_sentences(formulas)[:10]


def _extract_comparison_rows(sentences: List[str]) -> List[Dict[str, str]]:
    """Parse comparison sentences into structured rows when possible."""
    rows: List[Dict[str, str]] = []
    for s in sentences:
        clean = _condense_sentence(s)
        m = re.match(r"^(.+?)\b(?:whereas|while|unlike|in contrast to)\b(.+)$", clean, re.I)
        if m and len(m.group(1).split()) >= 2 and len(m.group(2).split()) >= 2:
            rows.append({
                "Concept / Side A": m.group(1).strip(" ,.;"),
                "Contrasted With / Side B": m.group(2).strip(" ,.;"),
            })
        else:
            rows.append({"Concept / Side A": clean, "Contrasted With / Side B": "See source notes"})
    return rows


def _get_gemini_api_key() -> str:
    """Resolve Gemini API key from environment, .env file, or Streamlit secrets."""
    env_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if env_key:
        return env_key
    for env_file in (Path(__file__).resolve().parent / ".env", Path(".env")):
        if env_file.exists():
            for line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                stripped = line.strip()
                if stripped.startswith("GEMINI_API_KEY="):
                    return stripped.split("=", 1)[1].strip().strip("\"'")
    try:
        secret_key = st.secrets.get("GEMINI_API_KEY", "")
        if secret_key:
            return str(secret_key).strip()
    except Exception:
        pass
    return ""


def _generate_gemini_summary(text: str, mode: str, api_key: str) -> Dict[str, object] | None:
    """Generate a high-quality structured study summary via Gemini REST API."""
    mode_instruction = {
        "quick": "Create a concise Quick Summary: 2-sentence overview, 2 crisp bullets per topic, max 5 definitions and 5 takeaways.",
        "detailed": "Create a thorough Detailed Summary: clear 3-sentence overview, well-organized topic explanations, processes, examples, definitions, comparisons, formulas, and takeaways.",
        "exam": "Create high-yield Exam Notes: focus on testable definitions, differences/comparisons, formulas, processes, and likely exam takeaways.",
    }.get(mode, "Create a thorough Detailed Summary.")

    prompt = (
        "You are an expert study assistant. Transform the following study material into clean, "
        "non-repetitive, easy-to-revise study notes. Rewrite raw sentences into crisp, clear points "
        "strictly grounded in the provided text without inventing facts, and never repeat the exact "
        "same point across Introduction, Topics, Definitions, and Key Takeaways.\n\n"
        f"Mode: {mode_instruction}\n\n"
        "Return ONLY valid JSON matching this exact schema:\n"
        "{\n"
        '  "chapter_introduction": "string",\n'
        '  "topics": [{\n'
        '    "title": "string",\n'
        '    "definition": "string",\n'
        '    "explanation": ["string"],\n'
        '    "process": ["string"],\n'
        '    "examples": ["string"],\n'
        '    "applications": ["string"]\n'
        "  }],\n"
        '  "definitions": ["Term — concise definition"],\n'
        '  "comparisons": ["Concept A vs Concept B: key difference"],\n'
        '  "formulas": ["string"],\n'
        '  "key_takeaways": ["string"]\n'
        "}\n\n"
        f"STUDY MATERIAL:\n{text[:28000]}"
    )

    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"gemini-2.5-flash:generateContent?key={api_key}"
    )
    payload = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "temperature": 0.2,
        },
    }).encode("utf-8")
    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
        parsed = json.loads(raw_text)
    except Exception:
        return None

    topics = []
    for item in parsed.get("topics", []) or []:
        topics.append({
            "title": str(item.get("title", "Topic")),
            "definition": str(item.get("definition", "")),
            "explanation": [str(x) for x in item.get("explanation", []) if str(x).strip()],
            "process": [str(x) for x in item.get("process", []) if str(x).strip()],
            "examples": [str(x) for x in item.get("examples", []) if str(x).strip()],
            "applications": [str(x) for x in item.get("applications", []) if str(x).strip()],
            "important_points": [str(x) for x in item.get("explanation", [])[:3] if str(x).strip()],
        })

    intro = str(parsed.get("chapter_introduction", "")).strip()
    takeaways = [str(x) for x in parsed.get("key_takeaways", []) if str(x).strip()]
    if not intro and not topics:
        return None

    return {
        "heading": "AI Notes Summary",
        "mode": mode,
        "engine": "gemini",
        "chapter_introduction": intro,
        "topics": topics,
        "definitions": [str(x) for x in parsed.get("definitions", []) if str(x).strip()],
        "comparisons": [str(x) for x in parsed.get("comparisons", []) if str(x).strip()],
        "formulas": [str(x) for x in parsed.get("formulas", []) if str(x).strip()],
        "key_takeaways": takeaways,
        "source_words": len(text.split()),
        "source_note": "Generated by Gemini AI directly from your uploaded notes.",
        "overview": " ".join(takeaways[:4]) or intro,
        "key_points": takeaways[:5],
        "explanation": "Synthesized by Gemini AI into non-repetitive, revision-ready notes.",
    }


def topic_explanation(
    title: str,
    content: str,
    keywords: List[str] | None = None,
    globally_used: set | None = None,
) -> Dict[str, object]:
    """Organize source sentences into non-overlapping, concise study note categories."""
    sentences = unique_sentences(split_sentences(content))
    if not sentences:
        return {
            "title": title,
            "definition": "",
            "explanation": [],
            "process": [],
            "examples": [],
            "applications": [],
            "important_points": [],
        }

    if globally_used is None:
        globally_used = set()

    local_used = set(globally_used)
    definition = ""
    for s in sentences:
        norm = _norm_key(s)
        if norm not in local_used and _is_definition_sentence(s):
            definition = _format_definition(s)
            local_used.add(norm)
            globally_used.add(norm)
            break

    process: List[str] = []
    examples: List[str] = []
    applications: List[str] = []
    remaining: List[str] = []

    for sentence in sentences:
        norm = _norm_key(sentence)
        if norm in local_used:
            continue
        condensed = _condense_sentence(sentence)
        if re.search(r"\b(for example|for instance|such as|e\.g\.|including)\b", sentence, re.I):
            examples.append(condensed)
            local_used.add(norm)
        elif re.search(r"\b(process|step|workflow|works by|working|pipeline|algorithm|calculat|predict|trained|stages?)\b", sentence, re.I):
            process.append(condensed)
            local_used.add(norm)
        elif re.search(r"\b(application|applied in|used for|used in|use case|helps to|benefits?)\b", sentence, re.I):
            applications.append(condensed)
            local_used.add(norm)
        else:
            remaining.append(sentence)

    if keywords:
        ranked_remaining = [item[3] for item in _score_sentences(remaining, keywords)]
        chosen_set = set(ranked_remaining[:5] or remaining[:5])
        ordered_explanation = [_condense_sentence(s) for s in remaining if s in chosen_set][:5]
        for s in remaining:
            if s in chosen_set:
                globally_used.add(_norm_key(s))
    else:
        ordered_explanation = [_condense_sentence(s) for s in remaining[:5]]
        for s in remaining[:5]:
            globally_used.add(_norm_key(s))

    for s_list in (process[:3], examples[:3], applications[:3]):
        for s in s_list:
            globally_used.add(_norm_key(s))

    important_points = unique_sentences(
        ([definition] if definition else []) + ordered_explanation + process[:2] + examples[:1]
    )[:5]

    return {
        "title": title,
        "definition": definition,
        "explanation": ordered_explanation,
        "process": unique_sentences(process)[:3],
        "examples": unique_sentences(examples)[:3],
        "applications": unique_sentences(applications)[:3],
        "important_points": important_points,
    }


def build_summary_sections(text: str, mode: str = "detailed") -> Dict[str, object]:
    """Build a concise, non-repetitive summary using Gemini AI when configured or smart local fallback."""
    cleaned_text = _clean_extracted_text(text)
    sentences = unique_sentences(split_sentences(cleaned_text))
    if not sentences:
        raise ValueError("The study material does not contain enough readable sentences.")

    api_key = _get_gemini_api_key()
    if api_key:
        ai_result = _generate_gemini_summary(cleaned_text, mode, api_key)
        if ai_result is not None:
            return ai_result

    keywords = extract_keywords(cleaned_text, 15)
    ranked = _score_sentences(sentences, keywords)

    # 1. Introduction: top 2-3 high-signal overview sentences, reserved so they don't repeat later
    intro_count = 2 if mode == "quick" else 3
    intro_indices = sorted(item[2] for item in ranked[:intro_count])
    intro_sentences = [_condense_sentence(sentences[idx]) for idx in intro_indices] or [
        _condense_sentence(s) for s in sentences[:min(3, len(sentences))]
    ]
    globally_used = {_norm_key(sentences[idx]) for idx in intro_indices} if intro_indices else {
        _norm_key(s) for s in sentences[:min(3, len(sentences))]
    }

    # 2. Definitions & Comparisons (extracted cleanly and reserved from takeaways)
    raw_definitions = [s for s in sentences if _is_definition_sentence(s) and _norm_key(s) not in globally_used]
    definitions = unique_sentences([_format_definition(s) for s in raw_definitions])[:10]
    for s in raw_definitions[:10]:
        globally_used.add(_norm_key(s))

    raw_comparisons = [
        s for s in sentences
        if re.search(r"\b(whereas|compared with|compared to|versus|vs\.?|difference between|unlike|in contrast)\b", s, re.I)
    ]
    comparisons = unique_sentences([_condense_sentence(s) for s in raw_comparisons])[:8]
    for s in raw_comparisons[:8]:
        globally_used.add(_norm_key(s))

    formulas = _extract_formulas(cleaned_text)

    # 3. Topic-wise sections (excluding already-used intro/definition/comparison sentences)
    sections = extract_topic_sections(cleaned_text)
    topics = [topic_explanation(item["title"], item["content"], keywords, globally_used) for item in sections]

    # 4. Key Takeaways: distinct high-scoring points not already shown in intro or definitions
    takeaway_candidates = [
        _condense_sentence(item[3]) for item in ranked
        if _norm_key(item[3]) not in globally_used
    ]
    if not takeaway_candidates:
        takeaway_candidates = [topic["important_points"][0] for topic in topics if topic["important_points"]]
    key_takeaways = unique_sentences(takeaway_candidates)[:6]

    if mode == "quick":
        topics = [
            {
                **topic,
                "explanation": topic["explanation"][:2],
                "process": topic["process"][:1],
                "examples": topic["examples"][:1],
                "applications": [],
            }
            for topic in topics
        ]
        definitions = definitions[:5]
        key_takeaways = key_takeaways[:4]
    elif mode == "exam":
        topics = [
            {
                **topic,
                "explanation": topic["explanation"][:3],
                "process": topic["process"][:2],
                "examples": topic["examples"][:2],
                "applications": topic["applications"][:2],
            }
            for topic in topics
        ]
        definitions = definitions[:10]
        key_takeaways = key_takeaways[:6]

    return {
        "heading": "AI Notes Summary",
        "mode": mode,
        "engine": "local",
        "chapter_introduction": " ".join(intro_sentences),
        "topics": topics,
        "definitions": definitions,
        "comparisons": comparisons,
        "formulas": formulas,
        "key_takeaways": key_takeaways,
        "source_words": len(cleaned_text.split()),
        "source_note": (
            "Generated with Local Smart Mode (deduplicated & condensed from your notes). "
            "Add GEMINI_API_KEY in .env or environment variables for full AI rewriting."
        ),
        "overview": " ".join(key_takeaways[:4]) or " ".join(intro_sentences),
        "key_points": key_takeaways[:5],
        "explanation": "Organized into distinct, non-repeating sections for faster revision.",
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


def _clean_xml_text(value: object) -> str:
    """Strip XML-illegal control characters before passing text to ReportLab."""
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(value))


def create_summary_pdf(summary: Dict[str, object]) -> bytes:
    """Create a local PDF download from the structured summary."""
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import inch
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    buffer = BytesIO()
    document = SimpleDocTemplate(buffer, pagesize=letter, rightMargin=.6 * inch, leftMargin=.6 * inch)
    styles = getSampleStyleSheet()
    story = [Paragraph("AI Notes Summary", styles["Title"])]
    story.append(Spacer(1, 10))
    story.append(Paragraph("<b>A. Chapter Introduction</b>", styles["Heading2"]))
    story.append(Paragraph(escape(_clean_xml_text(summary["chapter_introduction"])), styles["BodyText"]))
    for topic in summary["topics"]:
        story.append(Spacer(1, 8))
        story.append(Paragraph(f"<b>{escape(_clean_xml_text(topic['title']))}</b>", styles["Heading3"]))
        for sentence in topic["explanation"]:
            story.append(Paragraph(f"• {escape(_clean_xml_text(sentence))}", styles["BodyText"]))
    if summary["definitions"]:
        story.append(Paragraph("<b>C. Important Definitions</b>", styles["Heading2"]))
        for item in summary["definitions"]:
            story.append(Paragraph(f"• {escape(_clean_xml_text(item))}", styles["BodyText"]))
    if summary["formulas"]:
        story.append(Paragraph("<b>E. Formulas and Examples</b>", styles["Heading2"]))
        for item in summary["formulas"]:
            story.append(Paragraph(f"• {escape(_clean_xml_text(item))}", styles["BodyText"]))
    if summary["key_takeaways"]:
        story.append(Paragraph("<b>F. Key Takeaways</b>", styles["Heading2"]))
        for item in summary["key_takeaways"]:
            story.append(Paragraph(f"• {escape(_clean_xml_text(item))}", styles["BodyText"]))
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


SAMPLE_STUDY_NOTES = """Machine Learning Fundamentals

Supervised Learning
Supervised learning is defined as a machine learning paradigm where models learn from labeled training data.
In this approach, the algorithm maps input features to known target outputs by minimizing prediction error.
For example, email spam detection and house price prediction are common supervised learning applications.
Linear Regression predicts continuous numerical values using a weighted sum of input features.
Formula: y = m*x + b

Unsupervised Learning
Unsupervised learning refers to discovering hidden patterns and structure in unlabeled data without predefined outputs.
Supervised learning requires labeled datasets, whereas unsupervised learning groups data based on similarity alone.
Clustering algorithms such as K-Means partition data points into distinct groups for customer segmentation.

Model Evaluation and Generalization
Overfitting occurs when a model memorizes training noise and performs poorly on unseen test data.
Underfitting refers to a model that is too simple to capture the underlying trend in the data.
Cross-validation splits the dataset into multiple folds to estimate how well a model generalizes.
"""


def _generate_gemini_quiz(text: str, question_count: int, api_key: str) -> List[Dict[str, object]] | None:
    """Generate conceptual MCQs via Gemini REST API when a key is configured."""
    prompt = (
        f"Create {question_count} clear, conceptual multiple-choice questions strictly from the study material below. "
        "Each question must have exactly 4 distinct options and 1 correct answer that matches one of the options verbatim.\n"
        'Return ONLY valid JSON: {"questions": [{"question": "...", "options": ["A", "B", "C", "D"], "answer": "A"}]}\n\n'
        f"STUDY MATERIAL:\n{text[:20000]}"
    )
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"gemini-2.5-flash:generateContent?key={api_key}"
    )
    payload = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.3},
    }).encode("utf-8")
    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        parsed = json.loads(data["candidates"][0]["content"]["parts"][0]["text"])
        valid = []
        for item in parsed.get("questions", []):
            q = str(item.get("question", "")).strip()
            opts = [str(o).strip() for o in item.get("options", []) if str(o).strip()]
            ans = str(item.get("answer", "")).strip()
            if q and len(opts) == 4 and ans in opts:
                valid.append({"question": q, "options": opts, "answer": ans})
        return valid[:question_count] if valid else None
    except Exception:
        return None


def generate_quiz(text: str, question_count: int = 5) -> List[Dict[str, object]]:
    cleaned = _clean_extracted_text(text)
    api_key = _get_gemini_api_key()
    if api_key:
        ai_quiz = _generate_gemini_quiz(cleaned, question_count, api_key)
        if ai_quiz:
            return ai_quiz

    all_sentences = split_sentences(cleaned)
    sentences = [sentence for sentence in all_sentences if len(sentence.split()) >= 6] or all_sentences
    keywords = extract_keywords(cleaned, 20)
    if not sentences or not keywords:
        return []

    ranked = _score_sentences(sentences, keywords)
    candidate_sentences = [item[3] for item in ranked] if ranked else sentences

    questions = []
    seen_questions = set()
    for index, sentence in enumerate(candidate_sentences):
        if len(questions) >= question_count:
            break
        sentence_words = re.findall(r"[A-Za-z][A-Za-z'-]{3,}", sentence)
        answer = next(
            (word for word in sentence_words if word.lower() in keywords),
            keywords[index % len(keywords)],
        )
        answer = answer.title()
        pattern = re.compile(rf"\b{re.escape(answer)}\b", re.IGNORECASE)
        question_text = pattern.sub("_____ ", sentence, count=1).strip()
        if question_text == sentence:
            full_question = f"Which term from your notes best fits: “{sentence}”?"
        else:
            full_question = f"According to your notes, {question_text}"
        if full_question in seen_questions:
            continue
        seen_questions.add(full_question)
        options = [answer]
        seen_options = {answer.lower()}
        for candidate in _distractors(answer, keywords, sentence):
            if candidate.lower() not in seen_options:
                options.append(candidate)
                seen_options.add(candidate.lower())
            if len(options) == 4:
                break
        random.Random(f"{index}:{answer}:{sentence}").shuffle(options)
        questions.append(
            {
                "question": full_question,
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
        [data-testid="stAppDeployButton"],
        .stAppDeployButton,
        .stDeployButton {
            display: none !important;
        }
        [data-testid="stSidebar"],
        [data-testid="stSidebar"] > div:first-child,
        [data-testid="stSidebarContent"] {
            background: #172554 !important;
        }
        [data-testid="stSidebar"] {
        }
        [data-testid="stSidebarCollapseButton"] button,
        [data-testid="stExpandSidebarButton"] {
            width: 38px !important;
            height: 38px !important;
            border-radius: 10px !important;
            background: #18A999 !important;
            border: 1px solid rgba(255,255,255,.35) !important;
            color: #FFFFFF !important;
        }
        [data-testid="stSidebarCollapseButton"] button:hover,
        [data-testid="stExpandSidebarButton"]:hover {
            background: #128276 !important;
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
    st.session_state["summary_pdf_cache"] = {}
    st.session_state["topics"] = extract_topics(text)
    st.session_state["keywords"] = extract_keywords(text)
    st.session_state["quiz"] = generate_quiz(text)
    st.session_state["quiz_submitted"] = False
    st.session_state["score"] = None
    for key in list(st.session_state.keys()):
        if key.startswith("answer_"):
            del st.session_state[key]


def chart_layout(fig):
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
        f'<div class="empty-chart">📊<br><strong>{escape(message)}</strong><br>'
        "Complete an activity to see live analytics here.</div>",
        unsafe_allow_html=True,
    )


def render_metric_card(icon: str, label: str, value: str, detail: str) -> None:
    st.markdown(
        f'<div class="metric-card"><div class="metric-icon">{icon}</div>'
        f'<div><div class="metric-label">{escape(label)}</div>'
        f'<div class="metric-value">{escape(value)}</div><div class="metric-detail">{escape(detail)}</div>'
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
            import plotly.express as px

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
            import plotly.express as px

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
        ("📤", "Upload material", "Add your next study source.", render_upload_page, "Upload Study Material", "upload", "Open Upload →"),
        ("📝", "Read your summary", "Review the high-value points.", render_summary_page, "AI Notes Summary", "summary", "Open Summary →"),
        ("🎯", "Explore topics", "See keywords and connections.", render_topics_page, "Important Topics", "topics", "Open Topics →"),
        ("🧠", "Take a quiz", "Practice and track your score.", render_quiz_page, "Quiz Generator", "quiz", "Open Quiz →"),
    ]
    columns = st.columns(4)
    for column, (icon, title, description, target_fn, page_title, url_path, btn_label) in zip(columns, features):
        with column:
            st.markdown(
                f'<div class="card quick-card"><div class="quick-icon">{icon}</div>'
                f"<h3>{title}</h3><p>{description}</p></div>",
                unsafe_allow_html=True,
            )
            st.page_link(
                st.Page(target_fn, title=page_title, icon=icon, url_path=url_path),
                label=btn_label,
                use_container_width=True,
            )


def _render_topic_expanders(topics: List[Dict[str, object]], expanded: bool = True) -> None:
    """Render topic-wise breakdown expanders without duplicating markup."""
    for topic in topics:
        has_content = any((
            topic["definition"],
            topic["explanation"],
            topic["process"],
            topic["examples"],
            topic["applications"],
        ))
        if not has_content:
            continue
        with st.expander(f"📘 {topic['title']}", expanded=expanded):
            parts: List[str] = []
            if topic["definition"]:
                parts.extend(["**Definition**", str(topic["definition"])])
            if topic["explanation"]:
                if parts:
                    parts.append("")
                parts.extend(["**Key points**", *(f"- {sentence}" for sentence in topic["explanation"])])
            for label, key in (
                ("Working or process", "process"),
                ("Examples", "examples"),
                ("Applications", "applications"),
            ):
                if topic[key]:
                    if parts:
                        parts.append("")
                    parts.extend([f"**{label}**", *(f"- {sentence}" for sentence in topic[key])])
            st.markdown("\n".join(parts))


def render_upload_page() -> None:
    st.header("📤 Upload Study Material")
    st.markdown(
        '<div class="upload-illustration">📄 <span>+</span> 🧠</div>'
        '<p class="page-intro">Bring your study material into one focused workspace. '
        "Your notes remain available while you explore every page.</p>",
        unsafe_allow_html=True,
    )
    uploaded_file = st.file_uploader(
        "Upload TXT, PDF, DOCX, DOC, or MD",
        type=["txt", "pdf", "docx", "doc", "md"],
        help="Supported formats: TXT, MD, PDF, DOCX, and DOC.",
        key="study_file",
    )
    if uploaded_file is not None:
        st.markdown(
            f'<div class="file-info"><strong>📎 {escape(uploaded_file.name)}</strong>'
            f"<span>{uploaded_file.size / 1024:.1f} KB · {escape(uploaded_file.type or 'study file')}</span></div>",
            unsafe_allow_html=True,
        )
    pasted_notes = st.text_area(
        "Or paste your notes",
        height=180,
        placeholder="Paste your study material here...",
        key="pasted_notes",
    )
    col_gen, col_sample = st.columns([2, 1])
    with col_gen:
        generate_clicked = st.button("✨ Generate study guide", type="primary", use_container_width=True)
    with col_sample:
        sample_clicked = st.button("📚 Load Sample Notes", use_container_width=True)
    if sample_clicked:
        with st.spinner("Loading sample Machine Learning notes..."):
            process_notes(SAMPLE_STUDY_NOTES, "Sample_ML_Study_Notes.txt")
        st.success("Sample study notes loaded! Explore Summary, Topics, Flashcards, or Quiz.")
    if generate_clicked:
        text = pasted_notes.strip()
        if uploaded_file is not None:
            try:
                text = extract_uploaded_text(uploaded_file)
            except Exception as error:
                st.error(f"Could not read this file: {error}")
                return
        if not text:
            st.error("No readable text was found in this file. If it is a scanned/image-only PDF, paste the text directly.")
            return
        source_name = uploaded_file.name if uploaded_file is not None else "Pasted notes"
        with st.spinner("Building your study guide..."):
            progress = st.progress(0, text="Reading study material")
            progress.progress(45, text="Extracting key ideas")
            try:
                process_notes(text, source_name)
            except ValueError as error:
                progress.empty()
                st.error(str(error))
                return
            progress.progress(100, text="Study guide ready")
        st.success("Study guide generated! Your study guide is shown below.")

    if st.session_state["notes"] and st.session_state.get("summary_sections"):
        sections = st.session_state["summary_sections"]
        topics = st.session_state.get("topics", [])
        keywords = st.session_state.get("keywords", [])

        st.caption(
            f"Loaded material: {len(st.session_state['notes']):,} characters · "
            f"{sections.get('source_words', 0):,} words"
        )
        nav_cols = st.columns(3)
        with nav_cols[0]:
            st.page_link(st.Page(render_summary_page, title="AI Notes Summary", icon="📝", url_path="summary"), label="📝 Full Summary Page", use_container_width=True)
        with nav_cols[1]:
            st.page_link(st.Page(render_topics_page, title="Important Topics", icon="🎯", url_path="topics"), label="🎯 Topics & Mind Map", use_container_width=True)
        with nav_cols[2]:
            st.page_link(st.Page(render_quiz_page, title="Quiz Generator", icon="🧠", url_path="quiz"), label="🧠 Take Practice Quiz", use_container_width=True)

        st.markdown(
            f'<div class="summary-card"><div class="eyebrow">YOUR STUDY GUIDE</div>'
            f"<h3>📘 Chapter Overview</h3>"
            f"<p>{escape(str(sections['chapter_introduction']))}</p></div>",
            unsafe_allow_html=True,
        )
        if topics or keywords:
            pills_html = "".join(
                f'<span class="pill">{escape(str(item))}</span>'
                for item in (topics or keywords)
            )
            st.markdown(
                f'<div class="section-title">🎯 Key Topics</div>{pills_html}',
                unsafe_allow_html=True,
            )
        if sections.get("topics"):
            st.markdown('<div class="section-title">📝 Topic-wise Study Guide</div>', unsafe_allow_html=True)
            _render_topic_expanders(sections["topics"], expanded=True)
        if sections.get("definitions"):
            st.markdown('<div class="section-title">📌 Important Definitions</div>', unsafe_allow_html=True)
            st.markdown(
                "".join(
                    f'<div class="highlight-sentence">📌 {escape(str(item))}</div>'
                    for item in sections["definitions"][:8]
                ),
                unsafe_allow_html=True,
            )
        if sections.get("key_takeaways"):
            st.markdown('<div class="section-title">✅ Key Takeaways</div>', unsafe_allow_html=True)
            st.markdown(
                "".join(
                    f'<div class="highlight-sentence">✅ {escape(str(item))}</div>'
                    for item in sections["key_takeaways"]
                ),
                unsafe_allow_html=True,
            )
        with st.expander("Preview raw extracted notes"):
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
    engine_badge = "✨ Gemini AI" if sections.get("engine") == "gemini" else "⚡ Local Smart Mode"
    st.markdown(
        f'<div class="summary-card"><div class="eyebrow">AI-GENERATED REVISION GUIDE · {escape(engine_badge)}</div>'
        f"<h3>{escape(str(sections['heading']))} · {escape(selected_label)}</h3>"
        f"<p>{escape(str(sections['chapter_introduction']))}</p>"
        f"<p><strong>Note:</strong> {escape(str(sections.get('source_note', sections['explanation'])))}</p></div>",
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
        pdf_cache = st.session_state.setdefault("summary_pdf_cache", {})
        cache_key = (selected_mode, sections.get("engine", "local"), len(st.session_state["notes"]))
        if cache_key not in pdf_cache:
            pdf_cache[cache_key] = create_summary_pdf(sections)
        st.download_button(
            "📄 Download Summary PDF",
            pdf_cache[cache_key],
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
    _render_topic_expanders(sections["topics"], expanded=selected_mode != "quick")
    st.markdown('<div class="section-title">C. Important Definitions</div>', unsafe_allow_html=True)
    if sections["definitions"]:
        for definition in sections["definitions"]:
            text_def = str(definition)
            if " — " in text_def:
                term, desc = text_def.split(" — ", 1)
                st.markdown(f"- **{term}** — {desc}")
            else:
                st.markdown(f"- {text_def}")
    else:
        st.info("No explicit definition statements were found in the source.")
    st.markdown('<div class="section-title">D. Comparison Tables</div>', unsafe_allow_html=True)
    if sections["comparisons"]:
        st.table(_extract_comparison_rows([str(item) for item in sections["comparisons"]]))
    else:
        st.info("No explicit comparison statements were found in the source.")
    st.markdown('<div class="section-title">E. Formulas and Examples</div>', unsafe_allow_html=True)
    if sections["formulas"]:
        st.code("\n".join(sections["formulas"]))
    else:
        st.info("No formulas or calculation statements were found in the source.")
    st.markdown('<div class="section-title">F. Key Takeaways</div>', unsafe_allow_html=True)
    if sections["key_takeaways"]:
        st.markdown(
            "".join(
                f'<div class="highlight-sentence">✅ {escape(str(takeaway))}</div>'
                for takeaway in sections["key_takeaways"]
            ),
            unsafe_allow_html=True,
        )
    import plotly.express as px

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
    if st.session_state["topics"]:
        topic_columns = st.columns(max(1, min(3, len(st.session_state["topics"]))))
        for index, topic in enumerate(st.session_state["topics"]):
            with topic_columns[index % len(topic_columns)]:
                st.markdown(
                    f'<div class="topic-card"><div class="topic-number">{index + 1:02d}</div>'
                    f"<strong>{escape(str(topic))}</strong><p>Key idea detected in your notes</p></div>",
                    unsafe_allow_html=True,
                )
    else:
        st.info("No distinct topics were detected. Try adding longer sentences.")
    st.markdown('<div class="section-title">Keyword frequency</div>', unsafe_allow_html=True)
    if st.session_state["keywords"]:
        import plotly.express as px

        counts = Counter(
            word for word in re.findall(r"[A-Za-z][A-Za-z'-]{3,}", st.session_state["notes"].lower())
            if word in st.session_state["keywords"]
        )
        ordered_counts = counts.most_common()
        keyword_chart = px.bar(
            x=[count for _, count in ordered_counts],
            y=[word for word, _ in ordered_counts],
            orientation="h",
            labels={"x": "Frequency", "y": ""},
            color=[count for _, count in ordered_counts],
            color_continuous_scale=["#B8C2FF", "#18A999"],
        )
        keyword_chart.update_layout(
            title="Most frequent keywords",
            coloraxis_showscale=False,
            yaxis={"categoryorder": "total ascending"},
        )
        st.plotly_chart(chart_layout(keyword_chart), use_container_width=True, config={"displayModeBar": False})
    st.markdown('<div class="section-title">Knowledge map</div>', unsafe_allow_html=True)
    if st.session_state["keywords"]:
        import plotly.graph_objects as go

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
    answered_count = sum(
        1 for index in range(len(quiz))
        if st.session_state.get(f"answer_{index}") is not None
    )
    st.progress(answered_count / len(quiz), text=f"Quiz progress ({answered_count}/{len(quiz)} answered)")
    st.write(
        f"Answer all {len(quiz)} question{'s' if len(quiz) != 1 else ''}, "
        "then submit to see your score and correct answers."
    )
    answers = {}
    with st.form("quiz_form"):
        for index, item in enumerate(quiz):
            st.markdown(f"**{index + 1}. {item['question']}**")
            answers[index] = st.radio(
                "Choose one answer:",
                item["options"],
                index=None,
                key=f"answer_{index}",
                label_visibility="collapsed",
            )
        submitted = st.form_submit_button("✅ Submit quiz", use_container_width=True)
    if submitted:
        if any(answers[index] is None for index in range(len(quiz))):
            st.warning("Please select an answer for every question before submitting.")
        else:
            score = sum(answers[index] == item["answer"] for index, item in enumerate(quiz))
            st.session_state["score"] = score
            st.session_state["quiz_submitted"] = True
            st.session_state["attempts"].append({"score": score, "total": len(quiz)})
    if st.session_state["quiz_submitted"]:
        import plotly.graph_objects as go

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
        review_lines = []
        for index, item in enumerate(quiz):
            selected = st.session_state.get(f"answer_{index}", "No answer")
            icon = "✅" if selected == item["answer"] else "❌"
            review_lines.append(
                f"{icon} **{index + 1}. Correct answer:** {item['answer']} | Your answer: {selected}"
            )
        st.markdown("\n\n".join(review_lines))


def render_performance_page() -> None:
    st.header("📈 My Performance")
    attempts = st.session_state["attempts"]
    if not attempts:
        st.info("Complete the quiz to see your performance here.")
        return
    total_points = sum(attempt["score"] for attempt in attempts)
    total_questions = sum(attempt["total"] for attempt in attempts)
    average = total_points / total_questions if total_questions else 0
    best_attempt = max(
        attempts,
        key=lambda item: (item["score"] / max(item["total"], 1), item["score"]),
    )
    metric_columns = st.columns(3)
    with metric_columns[0]:
        render_metric_card("🔁", "Total attempts", str(len(attempts)), "Quiz sessions")
    with metric_columns[1]:
        render_metric_card("🏆", "Best score", f"{best_attempt['score']}/{best_attempt['total']}", "Personal best")
    with metric_columns[2]:
        render_metric_card("🎯", "Average accuracy", f"{average:.0%}", "Across all quizzes")
    import plotly.express as px
    import plotly.graph_objects as go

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



def _build_flashcards(sections: Dict[str, object]) -> List[Dict[str, str]]:
    """Build active-recall flashcards from extracted definitions, topics, and takeaways."""
    cards: List[Dict[str, str]] = []
    seen_fronts = set()
    for definition in sections.get("definitions", []) or []:
        text_def = str(definition)
        if " — " in text_def:
            term, desc = text_def.split(" — ", 1)
            key = term.lower().strip()
            if key not in seen_fronts:
                seen_fronts.add(key)
                cards.append({"front": f"Define: {term.strip()}", "back": desc.strip()})
    for topic in sections.get("topics", []) or []:
        title = str(topic.get("title", "")).strip()
        defn = str(topic.get("definition", "")).strip()
        expl = topic.get("explanation", []) or []
        back = defn or (" ".join(str(x) for x in expl[:2]))
        if title and back and title.lower() not in seen_fronts:
            seen_fronts.add(title.lower())
            cards.append({"front": f"Explain: {title}", "back": back})
    for idx, takeaway in enumerate(sections.get("key_takeaways", []) or [], start=1):
        t_str = str(takeaway).strip()
        if t_str and len(cards) < 12:
            cards.append({"front": f"Key Concept #{idx}", "back": t_str})
    return cards


def render_flashcards_page() -> None:
    st.header("🃏 Active Recall Flashcards")
    sections = st.session_state.get("summary_sections", {})
    if not st.session_state["notes"] or not sections:
        st.info("Upload or paste study material (or click Load Sample Notes) first.")
        return
    cards = _build_flashcards(sections)
    if not cards:
        st.info("Not enough structured concepts were found to build flashcards.")
        return
    st.session_state.setdefault("flashcard_index", 0)
    st.session_state.setdefault("flashcard_flipped", False)
    idx = st.session_state["flashcard_index"] % len(cards)
    card = cards[idx]

    st.progress((idx + 1) / len(cards), text=f"Card {idx + 1} of {len(cards)}")
    if st.session_state["flashcard_flipped"]:
        st.markdown(
            f'<div class="summary-card"><div class="eyebrow">ANSWER</div>'
            f"<h3>{escape(card['front'])}</h3><p>{escape(card['back'])}</p></div>",
            unsafe_allow_html=True,
        )
    else:
        st.markdown(
            f'<div class="summary-card"><div class="eyebrow">PROMPT · CLICK FLIP TO REVEAL</div>'
            f"<h3>{escape(card['front'])}</h3><p>Think through your answer before flipping.</p></div>",
            unsafe_allow_html=True,
        )

    c1, c2, c3 = st.columns(3)
    with c1:
        if st.button("⬅️ Previous", use_container_width=True):
            st.session_state["flashcard_index"] = (idx - 1) % len(cards)
            st.session_state["flashcard_flipped"] = False
            st.rerun()
    with c2:
        flip_label = "🙈 Hide Answer" if st.session_state["flashcard_flipped"] else "👀 Flip Card"
        if st.button(flip_label, type="primary", use_container_width=True):
            st.session_state["flashcard_flipped"] = not st.session_state["flashcard_flipped"]
            st.rerun()
    with c3:
        if st.button("Next ➡️", use_container_width=True):
            st.session_state["flashcard_index"] = (idx + 1) % len(cards)
            st.session_state["flashcard_flipped"] = False
            st.rerun()


def main() -> None:
    configure_page()
    initialize_state()
    pages = [
        st.Page(render_dashboard, title="Dashboard", icon="🏠", url_path="dashboard"),
        st.Page(render_upload_page, title="Upload Study Material", icon="📤", url_path="upload"),
        st.Page(render_summary_page, title="AI Notes Summary", icon="📝", url_path="summary"),
        st.Page(render_topics_page, title="Important Topics", icon="🎯", url_path="topics"),
        st.Page(render_flashcards_page, title="Flashcards", icon="🃏", url_path="flashcards"),
        st.Page(render_quiz_page, title="Quiz Generator", icon="🧠", url_path="quiz"),
        st.Page(render_performance_page, title="My Performance", icon="📈", url_path="performance"),
    ]
    navigation = st.navigation(pages, position="sidebar")
    with st.sidebar:
        st.markdown("## 📘 Smart Study Assistant")
        st.caption("Your focused learning workspace")
    navigation.run()


if __name__ == "__main__":
    main()