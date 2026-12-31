"""Tests for quack CLI."""

import tempfile
import unittest
from pathlib import Path

from quack import add_task, complete_task, load_tasks


class TestQuack(unittest.TestCase):
    def test_add_and_complete_task(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "tasks.json"
            t1 = add_task("First task", db)
            self.assertEqual(t1, {"id": 1, "title": "First task", "done": False})

            done = complete_task(1, db)
            self.assertTrue(done["done"])

            all_tasks = load_tasks(db)
            self.assertEqual(len(all_tasks), 1)
            self.assertTrue(all_tasks[0]["done"])

    def test_complete_missing_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "tasks.json"
            with self.assertRaises(ValueError):
                complete_task(99, db)


if __name__ == "__main__":
    unittest.main()
