import sys
import types
import unittest

try:
    import streamlit  # noqa: F401
except ImportError:
    st_stub = types.ModuleType("streamlit")
    st_stub.session_state = {}
    sys.modules["streamlit"] = st_stub

import app


class TestStudyAssistant(unittest.TestCase):
    def test_extract_text_from_txt_bytes(self):
        raw = "Supervised Learning\nModels learn from labeled data.".encode("utf-8")
        extracted = app.extract_text_from_bytes("notes.txt", raw)
        self.assertIn("Supervised Learning", extracted)

    def test_build_summary_sections_and_deduplication(self):
        summary = app.build_summary_sections(app.SAMPLE_STUDY_NOTES, mode="detailed")
        self.assertTrue(summary["chapter_introduction"])
        self.assertGreaterEqual(len(summary["topics"]), 2)
        self.assertEqual(summary["formulas"], ["Formula: y = m*x + b"])
        self.assertTrue(summary["comparisons"])

    def test_formula_ignores_urls(self):
        text = "Visit https://example.com?a=1&b=2 for info.\nFormula: E = m*c^2"
        formulas = app._extract_formulas(text)
        self.assertEqual(formulas, ["Formula: E = m*c^2"])

    def test_generate_quiz_structure(self):
        quiz = app.generate_quiz(app.SAMPLE_STUDY_NOTES, question_count=4)
        self.assertEqual(len(quiz), 4)
        for item in quiz:
            self.assertEqual(len(item["options"]), 4)
            self.assertIn(item["answer"], item["options"])

    def test_build_flashcards(self):
        summary = app.build_summary_sections(app.SAMPLE_STUDY_NOTES, mode="detailed")
        cards = app._build_flashcards(summary)
        self.assertGreaterEqual(len(cards), 3)
        for card in cards:
            self.assertTrue(card["front"])
            self.assertTrue(card["back"])


if __name__ == "__main__":
    unittest.main()