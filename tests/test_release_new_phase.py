"""A Dean's department release covers only the phases published before it.
Publishing a form of a phase that was not released removes the release."""
from feedback_system import db as db_module
from feedback_system.category_forms import unrelease_for_new_phase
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
        conn.execute("INSERT INTO dean_hod_releases(branch_id, published_by, published_at) "
                     "VALUES(?,?,?)", (b, 1, '2026-12-02T09:00:00+00:00'))
        # A second Phase I form published before the release: still covered.
        p1b = _form(conn, b, 'phase1', '2026-12-01T11:00:00')
        assert unrelease_for_new_phase(conn, p1b) is False and _released(conn, b)
        # A Phase II form published after the release: the release is removed.
        p2 = _form(conn, b, 'phase2', '2026-12-05T10:00:00')
        assert unrelease_for_new_phase(conn, p2) is True
        assert not _released(conn, b)
        conn.rollback()
