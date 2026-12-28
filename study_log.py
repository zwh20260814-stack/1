#!/usr/bin/env python3
"""Study Log: a tiny command-line study session tracker.

Sessions are stored as one JSON object per line (JSON Lines) so the data file
stays easy to inspect, back up, and edit by hand.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Iterable, Sequence

DEFAULT_DATA_FILE = Path.home() / ".study-log" / "sessions.jsonl"
ENV_DATA_FILE = "STUDY_LOG_FILE"
MAX_MINUTES = 24 * 60
SUBJECT_MAX_LENGTH = 60
NOTE_MAX_LENGTH = 500
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class StudyLogError(Exception):
    """Base class for errors that should be shown to the user."""


class ValidationError(StudyLogError):
    """Raised when user-supplied data is invalid."""


class StorageError(StudyLogError):
    """Raised when the data file cannot be read or written."""


@dataclass(frozen=True)
class Session:
    """One recorded study session."""

    id: int
    date: str
    minutes: int
    subject: str
    note: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "id": self.id,
            "date": self.date,
            "minutes": self.minutes,
            "subject": self.subject,
            "note": self.note,
        }

    @classmethod
    def from_dict(cls, raw: object) -> "Session":
        if not isinstance(raw, dict):
            raise ValueError("session must be a JSON object")
        try:
            session_id = raw["id"]
            session_date = raw["date"]
            minutes = raw["minutes"]
            subject = raw["subject"]
        except KeyError as exc:
            raise ValueError(f"missing field {exc.args[0]!r}") from exc
        note = raw.get("note", "")
        if isinstance(session_id, bool) or not isinstance(session_id, int) or session_id < 1:
            raise ValueError("id must be a positive integer")
        if isinstance(minutes, bool) or not isinstance(minutes, int) or not 1 <= minutes <= MAX_MINUTES:
            raise ValueError(f"minutes must be between 1 and {MAX_MINUTES}")
        if not isinstance(session_date, str) or not _is_valid_date(session_date):
            raise ValueError("date must be a valid YYYY-MM-DD string")
        if not isinstance(subject, str) or not subject.strip():
            raise ValueError("subject must be a non-empty string")
        if not isinstance(note, str):
            raise ValueError("note must be a string")
        return cls(
            id=session_id,
            date=session_date,
            minutes=minutes,
            subject=subject,
            note=note,
        )


@dataclass(frozen=True)
class Summary:
    """Aggregated totals for a collection of sessions."""

    total_minutes: int
    session_count: int
    by_subject: dict[str, int]
    by_date: dict[str, int]


def _is_valid_date(value: str) -> bool:
    if not _ISO_DATE_RE.fullmatch(value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _clean_date(value: str, field: str = "date") -> str:
    if not isinstance(value, str) or not _is_valid_date(value):
        raise ValidationError(f"{field} must be a valid date in YYYY-MM-DD format: {value!r}")
    return value


def _clean_minutes(minutes: object) -> int:
    if isinstance(minutes, bool) or not isinstance(minutes, int):
        raise ValidationError("minutes must be a whole number")
    if not 1 <= minutes <= MAX_MINUTES:
        raise ValidationError(f"minutes must be between 1 and {MAX_MINUTES}")
    return minutes


def _clean_subject(subject: object) -> str:
    if not isinstance(subject, str) or not subject.strip():
        raise ValidationError("subject must not be empty")
    value = subject.strip()
    if "\n" in value or "\r" in value:
        raise ValidationError("subject must be a single line")
    if len(value) > SUBJECT_MAX_LENGTH:
        raise ValidationError(f"subject must be at most {SUBJECT_MAX_LENGTH} characters")
    return value


def _clean_note(note: object) -> str:
    if note is None:
        return ""
    if not isinstance(note, str):
        raise ValidationError("note must be a string")
    value = note.strip()
    if "\n" in value or "\r" in value:
        raise ValidationError("note must be a single line")
    if len(value) > NOTE_MAX_LENGTH:
        raise ValidationError(f"note must be at most {NOTE_MAX_LENGTH} characters")
    return value


def resolve_data_file(override: str | os.PathLike[str] | None = None) -> Path:
    """Return the explicit path, the environment path, or the default path."""

    if override is not None:
        return Path(override).expanduser()
    env_value = os.environ.get(ENV_DATA_FILE)
    if env_value:
        return Path(env_value).expanduser()
    return DEFAULT_DATA_FILE


def load_sessions(data_file: str | os.PathLike[str] | None = None) -> list[Session]:
    """Read all sessions from JSON Lines, returning an empty list if missing."""

    path = resolve_data_file(data_file)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    except OSError as exc:
        raise StorageError(f"cannot read {path}: {exc}") from exc

    sessions: list[Session] = []
    seen_ids: set[int] = set()
    for line_number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            raw = json.loads(line)
            session = Session.from_dict(raw)
        except (json.JSONDecodeError, ValueError) as exc:
            raise StorageError(f"{path}:{line_number}: invalid session record ({exc})") from exc
        if session.id in seen_ids:
            raise StorageError(f"{path}:{line_number}: duplicate session id {session.id}")
        seen_ids.add(session.id)
        sessions.append(session)
    return sessions


def _append_session(session: Session, path: Path) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(session.to_dict(), ensure_ascii=False) + "\n")
    except OSError as exc:
        raise StorageError(f"cannot write {path}: {exc}") from exc


def _write_sessions(sessions: Sequence[Session], path: Path) -> None:
    """Atomically replace the data file with the given sessions."""

    payload = "".join(
        json.dumps(session.to_dict(), ensure_ascii=False) + "\n" for session in sessions
    )
    temp_name: str | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temp_name = tempfile.mkstemp(
            prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
        )
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
        temp_name = None
    except OSError as exc:
        raise StorageError(f"cannot write {path}: {exc}") from exc
    finally:
        if temp_name is not None:
            try:
                os.unlink(temp_name)
            except OSError:
                pass


def add_session(
    minutes: int,
    subject: str,
    *,
    note: str = "",
    on_date: str | None = None,
    data_file: str | os.PathLike[str] | None = None,
) -> Session:
    """Validate and append a new session, then return it."""

    clean_minutes = _clean_minutes(minutes)
    clean_subject = _clean_subject(subject)
    clean_note = _clean_note(note)
    if on_date is None:
        session_date = date.today().isoformat()
    else:
        session_date = _clean_date(on_date)
        if date.fromisoformat(session_date) > date.today():
            raise ValidationError(f"date cannot be in the future: {session_date}")

    path = resolve_data_file(data_file)
    existing = load_sessions(path)
    next_id = max((session.id for session in existing), default=0) + 1
    session = Session(
        id=next_id,
        date=session_date,
        minutes=clean_minutes,
        subject=clean_subject,
        note=clean_note,
    )
    _append_session(session, path)
    return session


def list_sessions(
    data_file: str | os.PathLike[str] | None = None,
    *,
    on_date: str | None = None,
    since: str | None = None,
    subject: str | None = None,
) -> list[Session]:
    """Return sessions sorted by date and id, optionally filtered."""

    if on_date is not None and since is not None:
        raise ValidationError("use either on_date or since, not both")
    if on_date is not None:
        on_date = _clean_date(on_date)
    if since is not None:
        since = _clean_date(since, "since")
    subject_key: str | None = None
    if subject is not None:
        subject_key = _clean_subject(subject).casefold()

    sessions = load_sessions(data_file)
    result: list[Session] = []
    for session in sessions:
        if on_date is not None and session.date != on_date:
            continue
        if since is not None and session.date < since:
            continue
        if subject_key is not None and session.subject.casefold() != subject_key:
            continue
        result.append(session)
    return sorted(result, key=lambda session: (session.date, session.id))


def delete_session(
    session_id: int, data_file: str | os.PathLike[str] | None = None
) -> bool:
    """Delete a session by id. Return False when the id does not exist."""

    if isinstance(session_id, bool) or not isinstance(session_id, int) or session_id < 1:
        raise ValidationError("id must be a positive integer")
    path = resolve_data_file(data_file)
    sessions = load_sessions(path)
    remaining = [session for session in sessions if session.id != session_id]
    if len(remaining) == len(sessions):
        return False
    _write_sessions(remaining, path)
    return True


def summarize_sessions(sessions: Iterable[Session]) -> Summary:
    """Aggregate an iterable of sessions without touching disk."""

    total_minutes = 0
    session_count = 0
    by_subject: dict[str, int] = {}
    by_date: dict[str, int] = {}
    for session in sessions:
        session_count += 1
        total_minutes += session.minutes
        by_subject[session.subject] = by_subject.get(session.subject, 0) + session.minutes
        by_date[session.date] = by_date.get(session.date, 0) + session.minutes
    return Summary(
        total_minutes=total_minutes,
        session_count=session_count,
        by_subject=by_subject,
        by_date=by_date,
    )


def stats(
    data_file: str | os.PathLike[str] | None = None,
    *,
    since: str | None = None,
    until: str | None = None,
) -> Summary:
    """Summarize sessions, optionally restricted to an inclusive date range."""

    if since is not None:
        since = _clean_date(since, "since")
    if until is not None:
        until = _clean_date(until, "until")
    if since is not None and until is not None and since > until:
        raise ValidationError("since must not be later than until")
    selected = [
        session
        for session in load_sessions(data_file)
        if (since is None or session.date >= since)
        and (until is None or session.date <= until)
    ]
    return summarize_sessions(selected)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="study-log",
        description="Track study sessions from the command line.",
        epilog=(
            "Data is stored at ~/.study-log/sessions.jsonl unless --file or "
            f"{ENV_DATA_FILE} is set."
        ),
    )
    parser.add_argument(
        "--file",
        metavar="PATH",
        help=f"Path to the sessions data file (overrides {ENV_DATA_FILE}).",
    )
    commands = parser.add_subparsers(dest="command", required=True, metavar="command")

    add = commands.add_parser("add", help="Log a study session.")
    add.add_argument("minutes", type=int, help="Duration in minutes (1-1440).")
    add.add_argument("subject", help="What you studied.")
    add.add_argument("--date", dest="on_date", metavar="YYYY-MM-DD", help="Session date (default: today).")
    add.add_argument("--note", default="", help="Optional one-line note.")

    listing = commands.add_parser("list", help="List recorded sessions.")
    date_filter = listing.add_mutually_exclusive_group()
    date_filter.add_argument("--date", dest="on_date", metavar="YYYY-MM-DD", help="Only sessions on this date.")
    date_filter.add_argument("--since", metavar="YYYY-MM-DD", help="Only sessions on or after this date.")
    listing.add_argument("--subject", help="Only sessions for this subject (case-insensitive).")

    delete = commands.add_parser("delete", help="Delete a session by id.")
    delete.add_argument("id", type=int, help="Session id shown by the list command.")

    stat = commands.add_parser("stats", help="Show totals for all or a date range.")
    stat.add_argument("--since", metavar="YYYY-MM-DD", help="Start date (inclusive).")
    stat.add_argument("--until", metavar="YYYY-MM-DD", help="End date (inclusive).")
    return parser


def _print_sessions(sessions: Sequence[Session]) -> None:
    if not sessions:
        print("No sessions found.")
        return
    print(f"{'ID':>3}  {'DATE':<10}  {'MIN':>4}  {'SUBJECT':<20}  NOTE")
    for session in sessions:
        print(
            f"{session.id:>3}  {session.date:<10}  {session.minutes:>4}  "
            f"{session.subject:<20}  {session.note}".rstrip()
        )


def _print_summary(summary: Summary) -> None:
    if summary.session_count == 0:
        print("No sessions found.")
        return
    print(f"Sessions: {summary.session_count}")
    print(f"Total:    {summary.total_minutes} min")
    print(f"Days:     {len(summary.by_date)}")
    print("By subject:")
    ordered = sorted(summary.by_subject.items(), key=lambda item: (-item[1], item[0].casefold()))
    for name, minutes in ordered:
        print(f"  {name:<20} {minutes:>4} min")


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    path = resolve_data_file(args.file)
    try:
        if args.command == "add":
            session = add_session(
                args.minutes,
                args.subject,
                note=args.note,
                on_date=args.on_date,
                data_file=path,
            )
            print(f"Logged session #{session.id}: {session.minutes} min of {session.subject} on {session.date}")
        elif args.command == "list":
            sessions = list_sessions(
                path, on_date=args.on_date, since=args.since, subject=args.subject
            )
            _print_sessions(sessions)
        elif args.command == "delete":
            if delete_session(args.id, path):
                print(f"Deleted session #{args.id}.")
            else:
                print(f"Session #{args.id} was not found.", file=sys.stderr)
                return 1
        elif args.command == "stats":
            _print_summary(stats(path, since=args.since, until=args.until))
    except StudyLogError as exc:
        print(f"study-log: error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
