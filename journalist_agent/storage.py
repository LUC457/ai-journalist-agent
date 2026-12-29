"""Stories, kept in one SQLite file on this computer."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from journalist_agent.schemas import Story, StoryError, utcnow

SCHEMA = """
CREATE TABLE IF NOT EXISTS stories (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    status TEXT NOT NULL,
    data TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS stories_created ON stories (created_at DESC);
"""


class StoryStore:
    def __init__(self, data_dir: Path) -> None:
        data_dir.mkdir(parents=True, exist_ok=True)
        self.path = data_dir / "stories.db"
        with self._connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=10)
        try:
            with db:
                yield db
        finally:
            db.close()

    def save(self, story: Story) -> None:
        story.updated_at = utcnow()
        with self._connect() as db:
            db.execute(
                "INSERT INTO stories (id, created_at, status, data) VALUES (?, ?, ?, ?) "
                "ON CONFLICT (id) DO UPDATE SET status = excluded.status, data = excluded.data",
                (story.id, story.created_at.isoformat(), story.status, story.model_dump_json()),
            )

    def get(self, story_id: str) -> Story | None:
        with self._connect() as db:
            row = db.execute("SELECT data FROM stories WHERE id = ?", (story_id,)).fetchone()
        return Story.model_validate_json(row[0]) if row else None

    def list(self, limit: int = 500) -> list[Story]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT data FROM stories ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [Story.model_validate_json(row[0]) for row in rows]

    def delete(self, story_id: str) -> bool:
        with self._connect() as db:
            return db.execute("DELETE FROM stories WHERE id = ?", (story_id,)).rowcount > 0

    def close_interrupted(self) -> None:
        """Runs cannot survive a restart. Say so instead of showing them as running forever."""
        with self._connect() as db:
            rows = db.execute("SELECT data FROM stories WHERE status = 'running'").fetchall()
        for row in rows:
            story = Story.model_validate_json(row[0])
            story.status = "failed"
            story.error = StoryError(
                kind="interrupted",
                message="The app was closed while this story was being written.",
                hint="Run it again to start over.",
            )
            self.save(story)
