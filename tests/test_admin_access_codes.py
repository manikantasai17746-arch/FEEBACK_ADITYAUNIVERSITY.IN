"""Admin control of teacher email updates and explicit permanent code resends."""
from io import BytesIO
from unittest.mock import Mock

import pytest

from feedback_system import db, mailer, teacher_report
from helpers import login_as_test_user, token_from
from test_permanent_access_code import _sheet_with_email
from test_photo_import_no_limit import _admin, _app

PAGE = '/admin/photos/access-codes'


@pytest.fixture()
def directory(monkeypatch):
    app = _app()
    client = _admin(app)
    mail = Mock(return_value=True)
    monkeypatch.setattr(mailer, 'send_email', mail)
    with app.app_context():
        ids = []
        for role, code, email, active in [
            ('teacher', 'CCM11', 'sample@example.com', 1),
            ('teacher', 'CCM12', 'old@college.edu', 1),
            ('teacher', 'CCM13', None, 1),
            ('teacher', 'CCM14', 'inactive@college.edu', 0),
            ('hod', 'HEAD', 'head@college.edu', 1)
        ]:
            ids.append(db.insert_id(
                'INSERT INTO users(role, username, emp_code, name, email, is_active, '
                'password_hash, email_verified, onboarding_complete) VALUES(?,?,?,?,?,?,?,1,1)',
                (role, code, code, 'Name ' + code, email, active, 'x')))
        db.get_db().commit()
        permanent = teacher_report.permanent_code(ids[0])
        db.execute("UPDATE teacher_access_codes SET emailed_at='2026-01-01 00:00:00', "
                   "emailed_to='sample@example.com' WHERE user_id=?", (ids[0],))
    return app, client, ids, mail, permanent


def _import_emails(c, addresses, replace=False):
    rows = [(code, 'Sample', address) for code, address in addresses]
    return c.post('/admin/photos/import', data={
        '_csrf': token_from(c, '/admin/photos/import'),
        'workbook': (BytesIO(_sheet_with_email(rows)), 'cc.xlsx'),
        'update_emails': '1' if replace else '0'})


def _send(c, uid, email):
    return c.post(f'{PAGE}/{uid}/send', data={
        '_csrf': token_from(c, PAGE), 'expected_email': email})


def test_replace_test_email_then_resend_same_code(directory):
    app, c, ids, mail, code = directory
    assert b'Test address' in c.get(PAGE).data
    assert _send(c, ids[0], 'sample@example.com').status_code == 400
    result = _import_emails(c, [('CCM11', 'updated@college.edu')])
    assert result.status_code == 200
    assert b'Previously emailed' in result.data
    page = c.get(PAGE).get_data(as_text=True)
    assert 'updated@college.edu' in page and 'data-status="Email changed"' in page
    assert '01 Jan 2026, 05:30' in page and code not in page
    assert _send(c, ids[0], 'sample@example.com').status_code == 409
    mail.assert_not_called()
    sent = _send(c, ids[0], 'updated@college.edu')
    assert sent.json['sent'] and sent.json['last_sent'] and code not in sent.text
    assert mail.call_count == 1
    assert mail.call_args.args[0] == 'updated@college.edu' and code in mail.call_args.args[2]
    with app.app_context():
        row = db.query('SELECT emailed_to, code FROM teacher_access_codes WHERE user_id=?',
                       (ids[0],), one=True)
        assert row['emailed_to'] == 'updated@college.edu' and row['code'] == code
        assert db.query('SELECT email_verified FROM users WHERE id=?', (ids[0],), one=True)[0] == 0
    assert b'data-status="Sent"' in c.get(PAGE).data
    _import_emails(c, [('CCM11', 'updated@college.edu')])
    assert mail.call_count == 1


def test_import_updates_real_email_only_with_opt_in(directory):
    app, c, ids, mail, _ = directory
    result = _import_emails(c, [('CCM12', 'new@college.edu'), ('CCM13', 'x@example.com')],
                            replace=True)
    assert result.status_code == 200
    assert mail.call_count == 1 and mail.call_args.args[0] == 'new@college.edu'
    _import_emails(c, [('CCM12', 'other@college.edu')])
    _import_emails(c, [('CCM12', 'sample@example.com'), ('CCM13', 'new@college.edu')], True)
    _import_emails(c, [('CCM12', ''), ('CCM13', 'bad-email')], True)
    with app.app_context():
        assert db.query('SELECT email FROM users WHERE id=?', (ids[1],), one=True)[0] == 'new@college.edu'
        assert not db.query('SELECT email FROM users WHERE id=?', (ids[2],), one=True)[0]
    assert mail.call_count == 1


def test_email_edit_and_mail_failure_preserve_history(directory):
    app, c, ids, mail, code = directory
    uid = ids[0]
    url = f'{PAGE}/{uid}/email'
    token = token_from(c, PAGE)
    for address in ['old@college.edu', 'x@example.com', 'not-an-email']:
        c.post(url, data={'_csrf': token, 'email': address})
        assert b'sample@example.com' in c.get(PAGE).data
    response = c.post(url, data={'_csrf': token, 'email': 'real@college.edu'})
    assert response.status_code == 302 and b'real@college.edu' in c.get(PAGE).data
    mail.assert_not_called()
    mail.return_value = False
    assert _send(c, uid, 'real@college.edu').status_code == 502
    assert b'data-status="Send failed"' in c.get(PAGE).data
    with app.app_context():
        row = db.query('SELECT * FROM teacher_access_codes WHERE user_id=?', (uid,), one=True)
        assert row['emailed_to'] == 'sample@example.com' and row['code'] == code
        assert row['emailed_at'] == '2026-01-01 00:00:00'
    mail.return_value = True
    assert _send(c, uid, 'real@college.edu').json['sent']
    with app.app_context():
        events = db.query("SELECT action, detail FROM audit_log WHERE entity_id=? "
                          "AND action LIKE 'teacher.access_code.%' ORDER BY id", (uid,))
        assert [e['action'] for e in events] == ['teacher.access_code.failed', 'teacher.access_code.sent']
        assert all(code not in (e['detail'] or '') for e in events)


def test_admin_only_active_teachers_csrf_and_no_arbitrary_recipient(directory):
    app, c, ids, mail, _ = directory
    assert app.test_client().get(PAGE).status_code == 302
    other = login_as_test_user(app.test_client(), 'hod', 'HEAD')
    assert other.get(PAGE).status_code == 403
    for action in ('send', 'email'):
        path = f'{PAGE}/{ids[1]}/{action}'
        assert c.post(path).status_code == 400
        assert other.post(path, data={'_csrf': token_from(other, '/profile')}).status_code == 403
    for uid in ids[3:]:
        assert _send(c, uid, 'other@college.edu').status_code == 404
    assert _send(c, ids[2], '').status_code == 400
    assert _send(c, ids[1], 'arbitrary@college.edu').status_code == 409
    mail.assert_not_called()
