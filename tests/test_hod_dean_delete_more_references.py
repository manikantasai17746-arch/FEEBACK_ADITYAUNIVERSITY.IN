"""Deleting a HOD / Dean who archived a semester, imported scores, reviewed tickets, etc.

Each of these left a row pointing at the account, and the database then refused the delete
("The account could not be deleted, and nothing was changed").
"""
import pytest

from feedback_system import db
from test_hod_dean_delete_references import (   # noqa: F401  (fixtures + helpers)
    ROLES, admin, app, delete_account, make_account, sent)


def _seed(app, acct):
    uid = acct['id']
    with app.app_context():
        ay = db.execute_returning_id("INSERT INTO academic_years(name) VALUES(?)", (f"AY{acct['tag']}",))
        sem = db.execute_returning_id("INSERT INTO semesters(number, label) VALUES(?,?)", (90, acct['tag']))
        db.execute("INSERT INTO semester_lifecycle(academic_year_id, semester_id, branch_id, status, "
                   "archived_by, restored_by) VALUES(?,?,?,'archived',?,?)",
                   (ay, sem, acct['branch'], uid, uid))
        for table, extra in (('historical_scores', ''), ('historical_faculty_scores', ", 'main'")):
            cols = 'faculty_type, ' if extra else ''
            db.execute(f"INSERT INTO {table}(program, emp_code, teacher_name, semester, subject, batch, "
                       f"{cols}imported_by) VALUES('P','E','T','1','S','B'{extra},?)", (uid,))
        db.execute("INSERT INTO user_status_history(user_id, old_status, new_status, effective_date, "
                   "changed_by) VALUES(?,?,?,?,?)", (uid, 'active', 'inactive', '2026-01-01', uid))
        form = db.query('SELECT id FROM feedback_forms WHERE created_by=?', (uid,), one=True)['id']
        db.execute("INSERT INTO form_tickets(form_id, hod_id, action, original_status, reason, created_at, "
                   "status, reviewed_by) VALUES(?,?,?,?,?,?,?,?)",
                   (form, uid, 'close', 'open', 'r', '2026-01-01', 'approved', uid))
        tt = db.execute_returning_id("INSERT INTO timetables(branch_id, semester_id, code, name) VALUES(?,?,?,?)",
                                     (acct['branch'], sem, acct['tag'], acct['tag']))
        teacher = db.execute_returning_id(
            "INSERT INTO users(role, username, emp_code, name, password_hash, is_active) "
            "VALUES('teacher',?,?,?,'x',1)", (acct['tag'] + 't', acct['tag'] + 't', 'T'))
        sess = db.execute_returning_id(
            "INSERT INTO class_sessions(timetable_id, subject_code, subject_name, teacher_user_id) "
            "VALUES(?,?,?,?)", (tt, 'S', 'S', teacher))
        db.execute("INSERT INTO class_replacements(old_session_id, old_teacher_user_id, kind, start_date, "
                   "changed_by, ended_by) VALUES(?,?,?,?,?,?)", (sess, teacher, 'temporary', '2026-01-01', uid, uid))
        return ay, sem


@pytest.mark.parametrize('role', ROLES)
def test_delete_works_after_archiving_importing_and_reviewing(app, admin, sent, role):
    acct = make_account(app, role)
    _seed(app, acct)
    page = delete_account(admin, sent, acct['id'])
    assert 'was permanently deleted' in page
    with app.app_context():
        count = lambda sql: db.query(sql, one=True)['n']          # noqa: E731
        assert count("SELECT COUNT(*) n FROM users WHERE id=%d" % acct['id']) == 0
        # history stays, only detached
        assert count("SELECT COUNT(*) n FROM semester_lifecycle WHERE archived_by IS NULL "
                     "AND restored_by IS NULL AND branch_id=%d" % acct['branch']) == 1
        assert count("SELECT COUNT(*) n FROM historical_scores WHERE imported_by IS NULL") == 1
        assert count("SELECT COUNT(*) n FROM historical_faculty_scores WHERE imported_by IS NULL") == 1
        assert count("SELECT COUNT(*) n FROM class_replacements WHERE changed_by IS NULL "
                     "AND ended_by IS NULL") == 1
        # the account's own tickets and status history go with it
        assert count("SELECT COUNT(*) n FROM form_tickets") == 0
        assert count("SELECT COUNT(*) n FROM user_status_history") == 0
