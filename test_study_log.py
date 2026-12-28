"""Unit tests for study_log.py (run with: python -m unittest -v)."""

from __future__ import annotations

import io
import os
import shutil
import unittest
import uuid
from contextlib import redirect_stderr, redirect_stdout
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import study_log


PROJECT_DIR = Path(__file__).resolve().parent


def days_ago(days: int) -> str:
    return (date.today() - timedelta(days=days)).isoformat()


class StudyLogApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = PROJECT_DIR / f".test-tmp-{uuid.uuid4().hex}"
        self.temp_dir.mkdir()
        self.addCleanup(shutil.rmtree, self.temp_dir, ignore_errors=True)
        self.data_file = self.temp_dir / "nested" / "sessions.jsonl"

    def test_add_and_load_roundtrip(self) -> None:
        past = days_ago(3)
        first = study_log.add_session(
            25, "  数学  ", note="  极限  ", on_date=past, data_file=self.data_file
        )
        second = study_log.add_session(40, "English", data_file=self.data_file)

        self.assertEqual(first, study_log.Session(1, past, 25, "数学", "极限"))
        self.assertEqual(second.id, 2)
        self.assertEqual(second.date, date.today().isoformat())
        self.assertEqual(study_log.load_sessions(self.data_file), [first, second])

        raw = self.data_file.read_text(encoding="utf-8")
        self.assertIn("数学", raw)
        self.assertEqual(len(raw.splitlines()), 2)
        self.assertTrue(raw.endswith("\n"))

    def test_rejects_invalid_session_input(self) -> None:
        cases = [
            ("zero minutes", 0, "Math", {}, "minutes"),
            ("negative minutes", -5, "Math", {}, "minutes"),
            ("too many minutes", 1441, "Math", {}, "minutes"),
            ("bool minutes", True, "Math", {}, "minutes"),
            ("blank subject", 30, "   ", {}, "subject"),
            ("long subject", 30, "x" * 61, {}, "subject"),
            ("multiline subject", 30, "Math\nPhysics", {}, "single line"),
            ("bad date", 30, "Math", {"on_date": "2026/01/02"}, "date"),
            ("impossible date", 30, "Math", {"on_date": "2026-02-30"}, "date"),
            ("future date", 30, "Math", {"on_date": (date.today() + timedelta(days=1)).isoformat()}, "future"),
            ("long note", 30, "Math", {"note": "n" * 501}, "note"),
            ("multiline note", 30, "Math", {"note": "a\nb"}, "single line"),
        ]
        for name, minutes, subject, kwargs, message in cases:
            with self.subTest(name=name):
                with self.assertRaises(study_log.ValidationError) as caught:
                    study_log.add_session(minutes, subject, data_file=self.data_file, **kwargs)
                self.assertIn(message, str(caught.exception).lower())
        self.assertFalse(self.data_file.exists())

    def test_list_filters_and_sorts(self) -> None:
        study_log.add_session(25, "Math", on_date=days_ago(2), data_file=self.data_file)
        study_log.add_session(30, "English", on_date=days_ago(3), data_file=self.data_file)
        study_log.add_session(15, "math", on_date=days_ago(1), data_file=self.data_file)

        self.assertEqual([s.id for s in study_log.list_sessions(self.data_file)], [2, 1, 3])
        self.assertEqual(
            [s.id for s in study_log.list_sessions(self.data_file, on_date=days_ago(1))], [3]
        )
        self.assertEqual(
            [s.id for s in study_log.list_sessions(self.data_file, since=days_ago(2))], [1, 3]
        )
        self.assertEqual(
            [s.id for s in study_log.list_sessions(self.data_file, subject="  MATH ")],
            [1, 3],
        )
        self.assertEqual(study_log.list_sessions(self.data_file, since=days_ago(0)), [])
        with self.assertRaises(study_log.ValidationError):
            study_log.list_sessions(self.data_file, on_date=days_ago(1), since=days_ago(2))
        with self.assertRaises(study_log.ValidationError):
            study_log.list_sessions(self.data_file, since="not-a-date")

    def test_stats_filters_and_breakdown(self) -> None:
        study_log.add_session(25, "Math", on_date=days_ago(4), data_file=self.data_file)
        study_log.add_session(35, "Math", on_date=days_ago(2), data_file=self.data_file)
        study_log.add_session(20, "English", on_date=days_ago(2), data_file=self.data_file)
        study_log.add_session(10, "English", on_date=days_ago(1), data_file=self.data_file)

        all_time = study_log.stats(self.data_file)
        self.assertEqual(all_time.session_count, 4)
        self.assertEqual(all_time.total_minutes, 90)
        self.assertEqual(all_time.by_subject, {"Math": 60, "English": 30})
        self.assertEqual(
            all_time.by_date,
            {days_ago(4): 25, days_ago(2): 55, days_ago(1): 10},
        )

        ranged = study_log.stats(self.data_file, since=days_ago(2), until=days_ago(2))
        self.assertEqual(ranged.session_count, 2)
        self.assertEqual(ranged.total_minutes, 55)
        self.assertEqual(ranged.by_subject, {"Math": 35, "English": 20})
        self.assertEqual(ranged.by_date, {days_ago(2): 55})

        empty = study_log.stats(self.data_file, since=days_ago(0))
        self.assertEqual(empty.session_count, 0)
        self.assertEqual(empty.total_minutes, 0)
        with self.assertRaises(study_log.ValidationError):
            study_log.stats(self.data_file, since=days_ago(1), until=days_ago(2))

    def test_delete_rewrites_file_and_preserves_other_ids(self) -> None:
        for minutes in (10, 20, 30):
            study_log.add_session(minutes, "Math", data_file=self.data_file)

        self.assertTrue(study_log.delete_session(2, self.data_file))
        self.assertEqual([s.id for s in study_log.load_sessions(self.data_file)], [1, 3])
        self.assertEqual(len(self.data_file.read_text(encoding="utf-8").splitlines()), 2)
        self.assertEqual([p.name for p in self.data_file.parent.iterdir()], ["sessions.jsonl"])
        self.assertFalse(study_log.delete_session(99, self.data_file))
        with self.assertRaises(study_log.ValidationError):
            study_log.delete_session(0, self.data_file)

        new_session = study_log.add_session(40, "Math", data_file=self.data_file)
        self.assertEqual(new_session.id, 4)

    def test_corrupt_or_duplicate_records_raise_storage_error(self) -> None:
        self.data_file.parent.mkdir(parents=True, exist_ok=True)
        self.data_file.write_text('{"id": 1, "date": "2026-01-01", "minutes": 10, "subject": "Math"}\n{oops\n', encoding="utf-8")
        with self.assertRaises(study_log.StorageError) as caught:
            study_log.load_sessions(self.data_file)
        self.assertIn(":2:", str(caught.exception))
        self.assertIn("invalid session record", str(caught.exception))

        record = '{"id": 1, "date": "2026-01-01", "minutes": 10, "subject": "Math"}\n'
        self.data_file.write_text(record + record, encoding="utf-8")
        with self.assertRaises(study_log.StorageError) as caught:
            study_log.load_sessions(self.data_file)
        self.assertIn("duplicate session id 1", str(caught.exception))

    def test_resolve_data_file_precedence(self) -> None:
        env_path = self.temp_dir / "from-env.jsonl"
        explicit = self.temp_dir / "explicit.jsonl"
        with patch.dict(os.environ, {study_log.ENV_DATA_FILE: str(env_path)}):
            self.assertEqual(study_log.resolve_data_file(), env_path)
            self.assertEqual(study_log.resolve_data_file(explicit), explicit)
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop(study_log.ENV_DATA_FILE, None)
            self.assertEqual(study_log.resolve_data_file(), study_log.DEFAULT_DATA_FILE)


class StudyLogCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = PROJECT_DIR / f".test-tmp-{uuid.uuid4().hex}"
        self.temp_dir.mkdir()
        self.addCleanup(shutil.rmtree, self.temp_dir, ignore_errors=True)
        self.data_file = self.temp_dir / "sessions.jsonl"

    def run_cli(self, *args: str) -> tuple[int, str, str]:
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = study_log.main(["--file", str(self.data_file), *args])
        return code, stdout.getvalue(), stderr.getvalue()

    def test_cli_roundtrip(self) -> None:
        past = days_ago(1)
        code, out, err = self.run_cli("add", "25", "Math", "--date", past, "--note", "limits")
        self.assertEqual(code, 0)
        self.assertIn("Logged session #1: 25 min of Math", out)
        self.assertEqual(err, "")

        code, out, _ = self.run_cli("add", "35", "Physics")
        self.assertEqual(code, 0)
        self.assertIn("Logged session #2: 35 min of Physics", out)

        code, out, _ = self.run_cli("list")
        self.assertEqual(code, 0)
        self.assertIn("ID", out)
        self.assertIn("Math", out)
        self.assertIn("Physics", out)
        self.assertIn("limits", out)

        code, out, _ = self.run_cli("list", "--subject", "math")
        self.assertEqual(code, 0)
        self.assertIn("Math", out)
        self.assertNotIn("Physics", out)

        code, out, _ = self.run_cli("stats", "--until", past)
        self.assertEqual(code, 0)
        self.assertIn("Sessions: 1", out)
        self.assertIn("Total:    25 min", out)
        self.assertIn("Math", out)
        self.assertNotIn("Physics", out)

        code, out, _ = self.run_cli("stats")
        self.assertEqual(code, 0)
        self.assertIn("Sessions: 2", out)
        self.assertIn("Total:    60 min", out)

        code, out, _ = self.run_cli("delete", "1")
        self.assertEqual(code, 0)
        self.assertIn("Deleted session #1.", out)

        code, out, _ = self.run_cli("list")
        self.assertEqual(code, 0)
        self.assertNotIn("Math", out)
        self.assertIn("Physics", out)

        code, _, err = self.run_cli("delete", "1")
        self.assertEqual(code, 1)
        self.assertIn("not found", err)

    def test_cli_reports_validation_errors(self) -> None:
        code, _, err = self.run_cli("add", "0", "Math")
        self.assertEqual(code, 2)
        self.assertIn("study-log: error:", err)
        self.assertIn("minutes", err)

        code, _, err = self.run_cli("add", "30", "Math", "--date", "2026-13-40")
        self.assertEqual(code, 2)
        self.assertIn("YYYY-MM-DD", err)

        code, _, err = self.run_cli("list", "--since", "bad")
        self.assertEqual(code, 2)
        self.assertIn("since", err)

        code, out, _ = self.run_cli("list")
        self.assertEqual(code, 0)
        self.assertIn("No sessions found.", out)
        code, out, _ = self.run_cli("stats")
        self.assertEqual(code, 0)
        self.assertIn("No sessions found.", out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
