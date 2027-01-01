"""FORMA Studio — SQLite WAL Persistence Layer (spec.md §4.1)."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


SCHEMA_SQL = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    kind TEXT NOT NULL,
    root_relpath TEXT NOT NULL UNIQUE,
    active_model_revision_id TEXT,
    archived_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS assets (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    relpath TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    mime TEXT NOT NULL,
    bytes INTEGER NOT NULL,
    width INTEGER,
    height INTEGER,
    provenance_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(project_id, relpath)
);
CREATE INDEX IF NOT EXISTS idx_assets_project ON assets(project_id);
CREATE INDEX IF NOT EXISTS idx_assets_sha256 ON assets(sha256);

CREATE TABLE IF NOT EXISTS photo_views (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    asset_id TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    mask_asset_id TEXT REFERENCES assets(id),
    camera_json TEXT NOT NULL DEFAULT '{}',
    qc_json TEXT NOT NULL DEFAULT '{}',
    excluded INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS model_revisions (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    parent_id TEXT REFERENCES model_revisions(id),
    engine_id TEXT NOT NULL,
    spec_json TEXT NOT NULL,
    blend_asset_id TEXT NOT NULL REFERENCES assets(id),
    glb_asset_id TEXT NOT NULL REFERENCES assets(id),
    qc_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_revisions_project ON model_revisions(project_id, created_at);

CREATE TABLE IF NOT EXISTS scenes (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    model_revision_id TEXT NOT NULL REFERENCES model_revisions(id),
    parent_id TEXT REFERENCES scenes(id),
    spec_json TEXT NOT NULL,
    blend_asset_id TEXT REFERENCES assets(id),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS render_sets (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    scene_id TEXT NOT NULL REFERENCES scenes(id),
    camera_id TEXT NOT NULL,
    settings_json TEXT NOT NULL,
    beauty_asset_id TEXT REFERENCES assets(id),
    manifest_asset_id TEXT REFERENCES assets(id),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS mockup_recipes (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    render_set_id TEXT REFERENCES render_sets(id),
    template_asset_id TEXT REFERENCES assets(id),
    psd_asset_id TEXT REFERENCES assets(id),
    preview_asset_id TEXT REFERENCES assets(id),
    slot_json TEXT NOT NULL DEFAULT '{}',
    recipe_asset_id TEXT REFERENCES assets(id),
    fidelity_actual TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    type TEXT NOT NULL,
    state TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    input_hash TEXT NOT NULL,
    input_json TEXT NOT NULL,
    progress_json TEXT NOT NULL DEFAULT '{}',
    attempts INTEGER NOT NULL DEFAULT 0,
    lease_owner TEXT,
    lease_until TEXT,
    heartbeat TEXT,
    error_json TEXT,
    parent_job_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(project_id, idempotency_key)
);
CREATE INDEX IF NOT EXISTS idx_jobs_project_state ON jobs(project_id, state);

CREATE TABLE IF NOT EXISTS job_events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    event_type TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_job_events_job_seq ON job_events(job_id, seq);

CREATE TABLE IF NOT EXISTS artifacts (
    id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    asset_id TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    checksum TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS model_packs (
    id TEXT NOT NULL,
    revision TEXT NOT NULL,
    manifest_json TEXT NOT NULL,
    state TEXT NOT NULL,
    install_path TEXT NOT NULL,
    verified_at TEXT,
    PRIMARY KEY (id, revision)
);

CREATE TABLE IF NOT EXISTS chat_messages (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    content_json TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS assistant_plans (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    session_id TEXT,
    expected_revision_id TEXT,
    plan_json TEXT NOT NULL,
    plan_hash TEXT NOT NULL,
    state TEXT NOT NULL,
    approved_at TEXT,
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS blender_sessions (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    provider_revision TEXT NOT NULL,
    instance_id TEXT NOT NULL,
    base_revision_id TEXT NOT NULL,
    state TEXT NOT NULL,
    last_heartbeat TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL
);
"""


class Database:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA busy_timeout = 30000;")
        return conn

    def _init_schema(self) -> None:
        with self.transaction() as conn:
            conn.executescript(SCHEMA_SQL)

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def recover_stale_jobs(self) -> int:
        """On startup, recover any jobs left running/cancel_requested from a prior crash."""
        now = utc_now()
        with self.transaction() as conn:
            rows = conn.execute(
                "SELECT id FROM jobs WHERE state IN ('running', 'cancel_requested')"
            ).fetchall()
            for row in rows:
                err = json.dumps(
                    {
                        "code": "HOST_NOT_READY",
                        "message": "Worker process terminated before job finished; originals untouched. Safe to retry.",
                        "retryable": True,
                        "details": {"recovered_on_startup": True},
                        "job_id": row["id"],
                    }
                )
                conn.execute(
                    "UPDATE jobs SET state = 'failed', error_json = ?, lease_owner = NULL, lease_until = NULL, updated_at = ? WHERE id = ?",
                    (err, now, row["id"]),
                )
                conn.execute(
                    "INSERT INTO job_events (job_id, event_type, payload_json, created_at) VALUES (?, ?, ?, ?)",
                    (
                        row["id"],
                        "job.error",
                        json.dumps({"job_id": row["id"], "stage": "recovery", "message": "Recovered interrupted job"}),
                        now,
                    ),
                )
            return len(rows)

    def backup_to(self, dest_path: Path) -> None:
        """Use SQLite backup API (never naive file copy of live WAL)."""
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        src = self._connect()
        dst = sqlite3.connect(dest_path)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
