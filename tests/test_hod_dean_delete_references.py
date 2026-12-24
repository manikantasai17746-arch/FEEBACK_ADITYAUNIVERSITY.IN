"""Regression: permanently deleting an HOD / Dean account (Bug B).

Deleting an HOD or Dean used to fail, with a raw database error shown to the admin, when the
account had enrolled an authenticator (``student_authenticators`` / ``student_backup_codes``)
or had ever switched a department's teacher-report link (``teacher_report_access.changed_by``).

Everything runs through the real admin routes (request code -> e-mailed code -> confirm).

The database defaults to a throwaway SQLite file.  Set ``FFS_TEST_DATABASE_URL`` to a
``postgresql://`` URL (an empty scratch database) to run the same tests on PostgreSQL.
"""
import os
import re
import tempfile
import uuid

import pytest

from feedback_system import create_app, db, mailer
from feedback_system import import_data as imp
from feedback_system.security import hash_password

from helpers import token_from

ROLES = ['hod', 'dean']
# Words that would show a database error to the admin.
LEAKS = ('violates', 'constraint', 'DETAIL', 'foreign key', 'IntegrityError', 'psycopg',
         'sqlite', 'Key (id)', 'SQLSTATE', 'teacher_report_access', 'historical_scores')


@pytest.fixture()
def app():
    tmp = tempfile.mkdtemp(prefix='ffs-hd-delete-')
    application = create_app({
        'TESTING': True, 'DATABASE': os.path.join(tmp, 't.db'),
        'DATABASE_URL': os.environ.get('FFS_TEST_DATABASE_URL') or None,
        'SECRET_KEY': 'k', 'AUTO_IMPORT': False, 'ADMIN_EMAIL': 'admin@college.edu',
        'ADMIN_PASSWORD': 'admin123', 'LOGIN_MAX_ATTEMPTS': 500,
        'REQUIRE_ACCOUNT_SETUP': False,
        'TOTP_ENCRYPTION_KEY': 'slFqyvDkoDYXvVZAqiTyPsKcY1ekJ684A0nVc5i4JME=',
    })
    with application.app_context():
        imp.ensure_admin(db.get_db(), 'admin@college.edu', 'admin123')
        db.get_db().commit()
    return application


@pytest.fixture()
def sent(monkeypatch):
    box = []
    monkeypatch.setattr(mailer, 'send_email',
                        lambda to, subject, text, html=None: box.append((to, text)) or True)
    monkeypatch.setenv('DELETE_OTP_EMAIL', 'approver@example.com')
    return box


@pytest.fixture()
def admin(app, sent):
    c = app.test_client()
    r = c.post('/admin/login', data={'email': 'admin@college.edu', 'password': 'admin123',
                                     '_csrf': token_from(c, '/admin/login')})
    assert r.status_code == 302
    return c


# ----------------------------------------------------------------------------- seed helpers
def _tag():
    return uuid.uuid4().hex[:8].upper()


def make_account(app, role):
    """An HOD/Dean with history rows that the delete must keep (detached) or restore."""
    with app.app_context():
        tag = _tag()
        uid = db.execute_returning_id(
            "INSERT INTO users(role, username, emp_code, name, email, password_hash, is_active, "
            "must_change_password) VALUES(?,?,?,?,?,?,1,0)",
            (role, tag, tag, f'{role} {tag}', f'{tag.lower()}@example.com', hash_password('x' * 12)))
        branch = db.execute_returning_id(
            "INSERT INTO branches(code, name) VALUES(?,?)", (f'BR{tag}', f'Branch {tag}'))
        db.execute("INSERT INTO notifications(user_id, title) VALUES(?,?)", (uid, 'n1'))
        db.execute("INSERT INTO user_department_scopes(user_id, branch_id, is_primary) "
                   "VALUES(?,?,1)", (uid, branch))
        db.execute("INSERT INTO audit_log(actor_user_id, actor_label, action) VALUES(?,?,?)",
                   (uid, f'{role} {tag}', f'seed.{tag}'))
        db.execute("INSERT INTO feedback_forms(title, created_by) VALUES(?,?)",
                   (f'Form {tag}', uid))
        db.execute("INSERT INTO allocation_history(allocation_key, action, actor_user_id) "
                   "VALUES(?,?,?)", (f'k{tag}', 'claim', uid))
        return {'id': uid, 'tag': tag, 'branch': branch, 'role': role}


def add_report_access(app, acct, enabled=1):
    with app.app_context():
        db.execute("INSERT INTO teacher_report_access(branch_id, enabled, changed_by) "
                   "VALUES(?,?,?)", (acct['branch'], enabled, acct['id']))


def add_authenticator(app, acct):
    with app.app_context():
        db.execute("INSERT INTO student_authenticators(user_id, secret_enc, status) "
                   "VALUES(?,?,'active')", (acct['id'], 'enc'))


def add_backup_codes(app, acct):
    with app.app_context():
        for i in range(3):
            db.execute("INSERT INTO student_backup_codes(user_id, code_hash) VALUES(?,?)",
                       (acct['id'], f'h{i}'))


TRIGGERS = {
    'report_access': lambda app, a: add_report_access(app, a),
    'authenticator': lambda app, a: add_authenticator(app, a),
    'backup_codes': lambda app, a: add_backup_codes(app, a),
    'combined': lambda app, a: (add_report_access(app, a), add_authenticator(app, a),
                                add_backup_codes(app, a)),
}


def snapshot(app, acct):
    uid, tag = acct['id'], acct['tag']
    with app.app_context():
        def n(sql, *args):
            return db.query(sql, args, one=True)['n']
        return {
            'user': n("SELECT COUNT(*) n FROM users WHERE id=?", uid),
            'notifications': n("SELECT COUNT(*) n FROM notifications WHERE user_id=?", uid),
            'scopes': n("SELECT COUNT(*) n FROM user_department_scopes WHERE user_id=?", uid),
            'audit_linked': n("SELECT COUNT(*) n FROM audit_log WHERE actor_user_id=?", uid),
            'audit_seed_rows': n("SELECT COUNT(*) n FROM audit_log WHERE action=?", f'seed.{tag}'),
            'forms_linked': n("SELECT COUNT(*) n FROM feedback_forms WHERE created_by=?", uid),
            'forms_total': n("SELECT COUNT(*) n FROM feedback_forms WHERE title=?", f'Form {tag}'),
            'alloc_linked': n("SELECT COUNT(*) n FROM allocation_history "
                              "WHERE actor_user_id=?", uid),
            'alloc_total': n("SELECT COUNT(*) n FROM allocation_history WHERE allocation_key=?",
                             f'k{tag}'),
            'report_linked': n("SELECT COUNT(*) n FROM teacher_report_access "
                               "WHERE changed_by=?", uid),
            'report_total': n("SELECT COUNT(*) n FROM teacher_report_access "
                              "WHERE branch_id=?", acct['branch']),
            'report_enabled': n("SELECT COALESCE(SUM(enabled),0) n FROM teacher_report_access "
                                "WHERE branch_id=?", acct['branch']),
            'authenticators': n("SELECT COUNT(*) n FROM student_authenticators "
                                "WHERE user_id=?", uid),
            'backup_codes': n("SELECT COUNT(*) n FROM student_backup_codes WHERE user_id=?", uid),
        }


def delete_account(client, sent, uid):
    """Run the real two-step flow; return the page the admin lands on after confirming."""
    sent.clear()
    client.post(f'/admin/accounts/hod-dean/{uid}/delete/request',
                data={'_csrf': token_from(client, '/admin/accounts/hod-dean')})
    code = re.search(r'\n\s+(\d{6})\n', sent[0][1]).group(1)
    tok = token_from(client, f'/admin/accounts/hod-dean/{uid}/delete')
    r = client.post(f'/admin/accounts/hod-dean/{uid}/delete',
                    data={'_csrf': tok, 'code': code}, follow_redirects=True)
    assert r.status_code == 200
    return r.get_data(as_text=True)


def audit_rows(app, action, uid):
    with app.app_context():
        return db.query("SELECT detail FROM audit_log WHERE action=? AND entity_id=?",
                        (action, uid))


# ------------------------------------------------------- successful deletes (each + combined)
@pytest.mark.parametrize('trigger', list(TRIGGERS))
@pytest.mark.parametrize('role', ROLES)
def test_delete_succeeds_and_keeps_history(app, admin, sent, role, trigger):
    acct = make_account(app, role)
    TRIGGERS[trigger](app, acct)
    before = snapshot(app, acct)

    page = delete_account(admin, sent, acct['id'])
    after = snapshot(app, acct)

    assert 'was permanently deleted' in page
    assert after['user'] == 0
    # Sign-in credentials of the deleted account are gone...
    assert after['authenticators'] == 0 and after['backup_codes'] == 0
    # ...personal rows are removed...
    assert after['notifications'] == 0 and after['scopes'] == 0
    # ...but every historical row survives, only detached from the account.
    assert after['audit_seed_rows'] == before['audit_seed_rows'] == 1
    assert after['audit_linked'] == 0
    assert after['forms_total'] == 1 and after['forms_linked'] == 0
    assert after['alloc_total'] == 1 and after['alloc_linked'] == 0
    # The department's report-link setting is kept exactly as it was.
    assert after['report_total'] == before['report_total']
    assert after['report_enabled'] == before['report_enabled']
    assert after['report_linked'] == 0


@pytest.mark.parametrize('role', ROLES)
def test_audit_keeps_who_changed_the_report_setting_and_records_the_delete(app, admin, sent, role):
    acct = make_account(app, role)
    add_report_access(app, acct)
    add_authenticator(app, acct)
    add_backup_codes(app, acct)
    delete_account(admin, sent, acct['id'])
    with app.app_context():
        # The seeded audit row keeps the person's name even though the user link is gone.
        row = db.query("SELECT actor_label, actor_user_id FROM audit_log WHERE action=?",
                       (f"seed.{acct['tag']}",), one=True)
    assert row['actor_label'] == f"{role} {acct['tag']}" and row['actor_user_id'] is None
    detail = audit_rows(app, 'admin.hod_dean_deleted', acct['id'])[0]['detail']
    assert 'Permanently deleted' in detail
    assert 'authenticator credential (1)' in detail and 'backup codes (3)' in detail
    assert '1 teacher-report access setting' in detail


@pytest.mark.parametrize('role', ROLES)
def test_account_without_blocking_references_still_deletes(app, admin, sent, role):
    acct = make_account(app, role)
    page = delete_account(admin, sent, acct['id'])
    assert 'was permanently deleted' in page and snapshot(app, acct)['user'] == 0
    detail = audit_rows(app, 'admin.hod_dean_deleted', acct['id'])[0]['detail']
    assert 'authenticator' not in detail and 'teacher-report' not in detail


@pytest.mark.parametrize('role', ROLES)
def test_deleting_one_account_leaves_other_accounts_untouched(app, admin, sent, role):
    victim = make_account(app, role)
    other = make_account(app, 'dean' if role == 'hod' else 'hod')
    for a in (victim, other):
        add_report_access(app, a)
        add_authenticator(app, a)
        add_backup_codes(app, a)
    other_before = snapshot(app, other)
    delete_account(admin, sent, victim['id'])
    assert snapshot(app, other) == other_before
    assert other_before['authenticators'] == 1 and other_before['backup_codes'] == 3


# ------------------------------------------------------ failed delete: full rollback, safe text
def _force_failure(app, acct):
    """class_sessions.teacher_user_id still points at users and the route does not detach it
    (a HOD who is also a timetable teacher), so the final DELETE fails *after* the route already
    removed credentials and notifications."""
    with app.app_context():
        sem = db.execute_returning_id("INSERT INTO semesters(number, label) VALUES(?,?)",
                                      (91, acct['tag']))
        tt = db.execute_returning_id(
            "INSERT INTO timetables(branch_id, semester_id, code, name) VALUES(?,?,?,?)",
            (acct['branch'], sem, acct['tag'], acct['tag']))
        db.execute("INSERT INTO class_sessions(timetable_id, subject_code, subject_name, "
                   "teacher_user_id) VALUES(?,?,?,?)", (tt, 'S', 'S', acct['id']))


@pytest.mark.parametrize('role', ROLES)
def test_failed_delete_rolls_back_completely_with_safe_message(app, admin, sent, role):
    acct = make_account(app, role)
    add_report_access(app, acct)
    add_authenticator(app, acct)
    add_backup_codes(app, acct)
    _force_failure(app, acct)
    before = snapshot(app, acct)
    assert before['authenticators'] == 1 and before['backup_codes'] == 3

    page = delete_account(admin, sent, acct['id'])

    assert snapshot(app, acct) == before                      # nothing at all changed
    with app.app_context():
        assert db.query("SELECT 1 FROM class_sessions WHERE teacher_user_id=?",
                        (acct['id'],), one=True)
    assert 'could not be deleted' in page and 'nothing was changed' in page
    assert 'was permanently deleted' not in page
    for word in LEAKS:
        assert word not in page, f'raw database text leaked: {word!r}'
    assert audit_rows(app, 'admin.hod_dean_delete_failed', acct['id'])
    assert not audit_rows(app, 'admin.hod_dean_deleted', acct['id'])
    detail = audit_rows(app, 'admin.hod_dean_delete_failed', acct['id'])[0]['detail']
    assert not any(word in detail for word in LEAKS)


@pytest.mark.parametrize('role', ROLES)
def test_wrong_code_deletes_nothing(app, admin, sent, role):
    acct = make_account(app, role)
    add_authenticator(app, acct)
    add_backup_codes(app, acct)
    before = snapshot(app, acct)
    admin.post(f"/admin/accounts/hod-dean/{acct['id']}/delete/request",
               data={'_csrf': token_from(admin, '/admin/accounts/hod-dean')})
    tok = token_from(admin, f"/admin/accounts/hod-dean/{acct['id']}/delete")
    admin.post(f"/admin/accounts/hod-dean/{acct['id']}/delete",
               data={'_csrf': tok, 'code': '000000'})
    assert snapshot(app, acct) == before


# --------------------------------------------------------------------- USER_REFERENCES guard
def _live_user_fks(app):
    with app.app_context():
        if db.using_postgres():
            rows = db.query(
                "SELECT c.conrelid::regclass::text AS t, a.attname AS col FROM pg_constraint c "
                "JOIN pg_attribute a ON a.attrelid=c.conrelid AND a.attnum = ANY(c.conkey) "
                "WHERE c.contype='f' AND c.confrelid='users'::regclass")
            return {(r['t'], r['col']) for r in rows}
        live = set()
        conn = db.get_db()
        for (table,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'"):
            for fk in conn.execute(f'PRAGMA foreign_key_list({table})'):
                if fk[2] == 'users':
                    live.add((table, fk[3]))
        return live


def test_user_references_lists_every_foreign_key_to_users(app):
    live = _live_user_fks(app)
    assert live == set(imp.USER_REFERENCES)
    assert ('teacher_report_access', 'changed_by') in imp.USER_REFERENCES
    assert ('historical_scores', 'imported_by') in imp.USER_REFERENCES
