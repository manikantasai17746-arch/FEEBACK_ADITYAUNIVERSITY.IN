"""Administrator can change a teacher's email from the photo manage page."""
import os
import tempfile

import pytest

from feedback_system import create_app
from feedback_system import db as db_module
from feedback_system.security import hash_password
from helpers import token_from


@pytest.fixture(scope='module')
def app():
    tmpdir = tempfile.mkdtemp(prefix='ffs-email-')
    return create_app({
        'TESTING': True, 'DATABASE': os.path.join(tmpdir, 'test.db'),
        'DATABASE_URL': None, 'SECRET_KEY': 'test-secret-email',
        'AUTO_IMPORT': False, 'ADMIN_EMAIL': 'admin@college.edu',
        'ADMIN_PASSWORD': 'admin123', 'REQUIRE_ACCOUNT_SETUP': False,
    })


def _user(role, code, email):
    db_module.execute(
        """INSERT INTO users(role, username, emp_code, name, email, password_hash,
                             is_active, onboarding_complete, email_verified)
           VALUES(?,?,?,?,?,?,1,1,1)""",
        (role, code, code, f'Name {code}', email, hash_password('pass12345')))
    return db_module.query('SELECT id FROM users WHERE username=?', (code,), one=True)['id']


@pytest.fixture()
def ctx(app):
    with app.app_context():
        t = _user('teacher', 'EMPT1', 'old@t.edu') if not db_module.query(
            "SELECT id FROM users WHERE username='EMPT1'", one=True) else None
        if t:
            _user('teacher', 'EMPT2', 'other@t.edu')
        row = db_module.query("SELECT id FROM users WHERE username='ADM1'", one=True)
        admin = row['id'] if row else _user('admin', 'ADM1', 'adm1@t.edu')
        db_module.execute("UPDATE users SET email='old@t.edu', email_verified=1, "
                          "onboarding_complete=1 WHERE username='EMPT1'")
    c = app.test_client()
    with c.session_transaction() as s:
        s['uid'] = admin
    return c


def _email(app):
    with app.app_context():
        r = db_module.query("SELECT email, email_verified, onboarding_complete FROM users "
                            "WHERE username='EMPT1'", one=True)
        return r['email'], r['email_verified'], r['onboarding_complete']


def test_admin_changes_email_and_must_reverify(app, ctx):
    page = ctx.get('/photos/manage/EMPT1').get_data(as_text=True)
    assert 'name="email"' in page and 'old@t.edu' in page
    tok = token_from(ctx, '/photos/manage/EMPT1')
    r = ctx.post('/photos/manage/EMPT1/email', data={'_csrf': tok, 'email': ' New@T.edu '})
    assert r.status_code == 302
    assert _email(app) == ('new@t.edu', 0, 0)


def test_invalid_and_duplicate_emails_are_rejected(app, ctx):
    tok = token_from(ctx, '/photos/manage/EMPT1')
    ctx.post('/photos/manage/EMPT1/email', data={'_csrf': tok, 'email': 'not-an-email'})
    ctx.post('/photos/manage/EMPT1/email', data={'_csrf': tok, 'email': 'other@t.edu'})
    assert _email(app) == ('old@t.edu', 1, 1)


def test_teacher_cannot_use_the_admin_route(app, ctx):
    with app.app_context():
        tid = db_module.query("SELECT id FROM users WHERE username='EMPT2'", one=True)['id']
    c = app.test_client()
    with c.session_transaction() as s:
        s['uid'] = tid
    assert c.post('/photos/manage/EMPT1/email', data={'email': 'x@t.edu'}).status_code in (302, 400, 403)
    assert _email(app)[0] == 'old@t.edu'
