"""Admin control of teacher email addresses. Nothing is ever e-mailed to the teacher."""
from io import BytesIO
from unittest.mock import Mock

import pytest

from feedback_system import db, mailer
from helpers import login_as_test_user, token_from
from test_permanent_access_code import _sheet_with_email
from test_photo_import_no_limit import _admin, _app

PAGE = '/admin/photos/teacher-emails'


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
    return app, client, ids, mail


def _import_emails(c, addresses, replace=False):
    rows = [(code, 'Sample', address) for code, address in addresses]
    return c.post('/admin/photos/import', data={
        '_csrf': token_from(c, '/admin/photos/import'),
        'workbook': (BytesIO(_sheet_with_email(rows)), 'cc.xlsx'),
        'update_emails': '1' if replace else '0'})


def _email_of(app, uid):
    with app.app_context():
        return db.query('SELECT email FROM users WHERE id=?', (uid,), one=True)['email']


def test_page_lists_active_teachers_and_has_no_send_controls(directory):
    app, c, ids, mail = directory
    page = c.get(PAGE).get_data(as_text=True)
    for status in ('Test address', 'Email saved', 'No email'):
        assert f'data-status="{status}"' in page
    assert 'inactive@college.edu' not in page and 'head@college.edu' not in page
    for gone in ('Send code', 'Resend code', 'Send selected', 'send-dialog', 'access code'):
        assert gone not in page
    mail.assert_not_called()


def test_import_replaces_test_email_and_sends_nothing(directory):
    app, c, ids, mail = directory
    result = _import_emails(c, [('CCM11', 'updated@college.edu')])
    assert result.status_code == 200
    assert b'Emails saved on teachers' in result.data
    assert b'emailed' not in result.data and b'Send' not in result.data
    assert _email_of(app, ids[0]) == 'updated@college.edu'
    with app.app_context():
        assert db.query('SELECT email_verified FROM users WHERE id=?', (ids[0],), one=True)[0] == 0
        assert not db.query('SELECT 1 FROM teacher_access_codes WHERE emailed_at IS NOT NULL',
                            one=True)
    mail.assert_not_called()


def test_import_updates_real_email_only_with_opt_in(directory):
    app, c, ids, mail = directory
    _import_emails(c, [('CCM12', 'other@college.edu')])
    assert _email_of(app, ids[1]) == 'old@college.edu'
    result = _import_emails(c, [('CCM12', 'new@college.edu'), ('CCM13', 'x@example.com')],
                            replace=True)
    assert result.status_code == 200
    _import_emails(c, [('CCM12', 'sample@example.com'), ('CCM13', 'new@college.edu')], True)
    _import_emails(c, [('CCM12', ''), ('CCM13', 'bad-email')], True)
    assert _email_of(app, ids[1]) == 'new@college.edu'
    assert not _email_of(app, ids[2])
    mail.assert_not_called()


def test_email_edit_validates_and_sends_nothing(directory):
    app, c, ids, mail = directory
    uid = ids[0]
    url = f'{PAGE}/{uid}/email'
    token = token_from(c, PAGE)
    for address in ['old@college.edu', 'x@example.com', 'not-an-email']:
        c.post(url, data={'_csrf': token, 'email': address})
        assert _email_of(app, uid) == 'sample@example.com'
    response = c.post(url, data={'_csrf': token, 'email': 'real@college.edu'})
    assert response.status_code == 302 and b'real@college.edu' in c.get(PAGE).data
    assert _email_of(app, uid) == 'real@college.edu'
    mail.assert_not_called()


def test_admin_only_active_teachers_csrf_and_no_send_route(directory):
    app, c, ids, mail = directory
    assert app.test_client().get(PAGE).status_code == 302
    other = login_as_test_user(app.test_client(), 'hod', 'HEAD')
    assert other.get(PAGE).status_code == 403
    path = f'{PAGE}/{ids[1]}/email'
    assert c.post(path).status_code == 400
    assert other.post(path, data={'_csrf': token_from(other, '/profile')}).status_code == 403
    token = token_from(c, PAGE)
    for uid in ids[3:]:
        assert c.post(f'{PAGE}/{uid}/email', data={'_csrf': token,
                                                   'email': 'other@college.edu'}).status_code == 404
    # The old "send access code" endpoint no longer exists.
    assert c.post(f'{PAGE}/{ids[1]}/send', data={'_csrf': token}).status_code == 404
    mail.assert_not_called()
