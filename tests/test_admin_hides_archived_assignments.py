"""Archived semesters disappear from Admin teacher assignments, and return on restore."""
from feedback_system import db, services
from feedback_system import semester_lifecycle as lc
from test_semester_lifecycle import (SEM3, admin_user, app, load, term)  # noqa: F401


def test_archive_hides_and_restore_returns_assignments(app):
    load(app, 3, '2025-26', SEM3)
    with app.app_context():
        uid = db.query("SELECT id FROM users WHERE emp_code='T1' AND role='teacher'", one=True)['id']

        def count():
            row = next(r for r in services.teachers_list() if r['id'] == uid)
            return len(services.admin_teacher_sessions(uid)), row['sessions']

        before = count()
        assert before[0] > 0 and before[1] > 0

        token = term(app, 3, '2025-26')
        lc.archive_terms(db.get_db(), [token], None, 'done', True)
        assert count() == (0, 0)

        lc.restore_term(db.get_db(), token, admin_user(app), 'check restore')
        assert count() == before
