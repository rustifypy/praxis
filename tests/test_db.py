"""The schema version: a file another version made is refused with the steps to start again,
before anything reads a column it does not have."""

import sqlite3

import pytest

from praxis.core import db


async def test_a_new_file_is_stamped_and_reopens(tmp_path):
    path = tmp_path / "new.db"
    await db.create_tables(path)
    with sqlite3.connect(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION
    assert db.refusal(path) == ""
    await db.create_tables(path)


async def test_a_file_another_version_made_is_refused_with_the_steps(tmp_path):
    path = tmp_path / "other.db"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE chats (id TEXT PRIMARY KEY)")
    said = db.refusal(path)
    assert "schema 0" in said and "hand-overs" in said and "drafts" in said
    with pytest.raises(db.StaleDatabase):
        await db.create_tables(path)


def test_a_missing_file_is_not_a_refusal(tmp_path):
    assert db.refusal(tmp_path / "nothing.db") == ""
