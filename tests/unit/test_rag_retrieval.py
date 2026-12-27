from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from app.brain.memory.retrieval import KnowledgeBase, Passage, retrieve


class RetrievalTests(TestCase):
    def test_ranks_relevant_passages_and_ignores_unrelated(self):
        passages = [
            Passage("memory/editor", "VS Code"),
            Passage("knowledge/project.md", "Friday uses Python and PySide6."),
            Passage("knowledge/finance.md", "Stocks and bonds"),
        ]
        self.assertEqual(retrieve("which editor do I use", passages), ["[memory/editor] VS Code"])
        self.assertEqual(retrieve("quantum physics", passages), [])
        self.assertIn("PySide6", retrieve("Python project", passages)[0])

    def test_hindi_and_hinglish_queries(self):
        passages = [Passage("knowledge/study.txt", "परीक्षा में नेटवर्क और जावा हैं")]
        self.assertTrue(retrieve("परीक्षा क्या है", passages))
        self.assertTrue(retrieve("java ki exam", [Passage("study", "Java exam syllabus")]))

    def test_context_budget_and_limit(self):
        passages = [Passage(f"note-{i}", f"python note {i}") for i in range(10)]
        result = retrieve("python", passages, limit=3, budget=60)
        self.assertLessEqual(len(result), 3)
        self.assertLessEqual(sum(len(line) + 1 for line in result), 61)

    def test_documents_update_and_removed_files_disappear(self):
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            note = folder / "project.md"
            note.write_text("Old project: Python", encoding="utf-8")
            (folder / ".env").write_text("SECRET=not-for-indexing", encoding="utf-8")
            (folder / "large.txt").write_bytes(b"a" * (KnowledgeBase.MAX_BYTES + 1))
            (folder / "other.pdf").write_text("not an allowed file", encoding="utf-8")
            index = KnowledgeBase(folder)
            self.assertEqual(len(index.passages()), 1)
            self.assertTrue(retrieve("Python", index.passages()))
            note.write_text("New project: Java and React", encoding="utf-8")
            self.assertEqual(retrieve("Python", index.passages()), [])
            self.assertTrue(retrieve("React", index.passages()))
            note.unlink()
            self.assertEqual(index.passages(), [])
