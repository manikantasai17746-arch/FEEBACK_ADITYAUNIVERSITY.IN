"""A Dean's department release covers only the phases published before it.
Publishing a form of a phase that was not released removes the release."""
import sqlite3
import tempfile

from feedback_system import db as db_module
from feedback_system.category_forms import unrelease_for_new_phase
from feedback_system.db import run_migrations
from test_hod_department_selector import app, world  # noqa: F401


def _form(conn, branch, phase, published_at, status='open'):
    cur = conn.execute(
        "INSERT INTO feedback_forms(branch_id, phase, status, published_at, title, category, "
        "is_deleted) VALUES(?,?,?,?,?,?,0)",
        (branch, phase, status, published_at, 'T', 'main'))
    return cur.lastrowid


def _released(conn, branch):
    return conn.execute('SELECT 1 FROM dean_hod_releases WHERE branch_id=?', (branch,)).fetchone()


def test_new_phase_removes_release_and_old_phase_does_not(app, world):
    with app.app_context():
        conn = db_module.get_db()
        b = world['CSE']
        conn.execute('DELETE FROM dean_hod_releases')
        p1 = _form(conn, b, 'phase1', '2026-12-01T10:00:00')
        conn.execute("INSERT INTO dean_hod_releases(branch_id, published_by, published_at, "
                     "legacy_migrated) VALUES(?,?,?,0)",
                     (b, 1, '2026-12-02T09:00:00+00:00'))
        # A second Phase I form published before the release: still covered.
        p1b = _form(conn, b, 'phase1', '2026-12-01T11:00:00')
        assert unrelease_for_new_phase(conn, p1b) is False and _released(conn, b)
        # A Phase II form published after the release: the release is removed.
        p2 = _form(conn, b, 'phase2', '2026-12-05T10:00:00')
        assert unrelease_for_new_phase(conn, p2) is True
        assert not _released(conn, b)
        conn.rollback()


def test_new_form_revokes_only_its_phase_release(app, world):
    with app.app_context():
        conn = db_module.get_db()
        branch = world['CSE']
        conn.execute('DELETE FROM dean_hod_releases')
        conn.execute('DELETE FROM dean_hod_phase_releases')
        conn.execute(
            """INSERT INTO dean_hod_phase_releases(branch_id, phase, published_at)
               VALUES(?, 'phase1', '2026-12-02T09:00:00')""", (branch,))
        conn.execute(
            """INSERT INTO dean_hod_phase_releases(branch_id, phase, published_at)
               VALUES(?, 'phase2', '2026-12-02T09:00:00')""", (branch,))
        new_phase1 = _form(conn, branch, 'phase1', '2026-12-05T10:00:00')
        assert unrelease_for_new_phase(conn, new_phase1) is True
        remaining = {r['phase'] for r in conn.execute(
            'SELECT phase FROM dean_hod_phase_releases WHERE branch_id=?', (branch,))}
        assert remaining == {'phase2'}
        conn.rollback()


def test_migration_converts_existing_release_to_covered_phases_only():
    with tempfile.TemporaryDirectory(prefix='ffs-release-migration-') as tmp:
        path = f'{tmp}/legacy.db'
        conn = sqlite3.connect(path)
        conn.executescript("""
            CREATE TABLE feedback_system_schema_migrations(version INTEGER PRIMARY KEY);
            INSERT INTO feedback_system_schema_migrations(version) VALUES(43);
            CREATE TABLE dean_hod_releases(
                branch_id INTEGER PRIMARY KEY, published_by INTEGER, published_at TEXT NOT NULL);
            INSERT INTO dean_hod_releases VALUES(7, 11, '2026-12-02T09:00:00');
            CREATE TABLE feedback_forms(
                id INTEGER PRIMARY KEY, branch_id INTEGER, phase TEXT, published_at TEXT,
                is_deleted INTEGER DEFAULT 0);
            INSERT INTO feedback_forms VALUES(1, 7, 'phase1', '2026-12-01T10:00:00', 0);
            INSERT INTO feedback_forms VALUES(2, 7, 'phase2', '2026-12-05T10:00:00', 0);
        """)
        conn.close()

        run_migrations(path)

        conn = sqlite3.connect(path)
        assert conn.execute(
            'SELECT branch_id, phase FROM dean_hod_phase_releases').fetchall() == [(7, 'phase1')]
        assert conn.execute(
            'SELECT legacy_migrated FROM dean_hod_releases WHERE branch_id=7').fetchone() == (1,)
        conn.execute(
            "INSERT INTO dean_hod_releases(branch_id, published_at) VALUES(8, 'now')")
        assert conn.execute(
            'SELECT legacy_migrated FROM dean_hod_releases WHERE branch_id=8').fetchone() == (1,)
        conn.close()
