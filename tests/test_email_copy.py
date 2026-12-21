"""Exercise copy link issuance and redemption with synthetic messages only."""
import re

import pytest

from feedback_system import db, mailer
from test_photo_import_no_limit import _app


@pytest.fixture()
def app(monkeypatch):
    monkeypatch.setenv('APP_BASE_URL', 'https://portal.test')
    return _app()


def link_for(app, credentials=False):
    with app.test_request_context('/', base_url='https://untrusted.test'):
        if credentials:
            html = mailer.credentials_email('hod', '00123', 'Example', 'Sample-Temp_Only',
                                             'https://portal.test/login')[2]
        else:
            html = mailer.code_email('012345', 'student_login', 10)[2]
    return re.search(r'https://portal.test/email-copy#(?:login|otp)\.([^"]+)', html)[1]


@pytest.mark.parametrize('login', [False, True])
def test_single_use(app, login):
    client = app.test_client()
    key = link_for(app, login)
    values = {'employee': '00123', 'password': 'Sample-Temp_Only'} if login else {'otp': '012345'}
    with app.app_context():
        row = db.query('SELECT * FROM email_copy_links', one=True)
        assert key not in str(dict(row))
        assert row['ciphertext'].startswith('gAAAA')
    page = client.get('/email-copy')
    assert page.status_code == 200 and page.headers['Referrer-Policy'] == 'no-referrer'
    assert key not in page.text and 'Sample-Temp_Only' not in page.text
    assert client.post('/email-copy', data={'key': key}).status_code == 400
    with client.session_transaction() as s:
        token = s['token']
    def use(k):
        return client.post('/email-copy', data={'_csrf': token, 'key': k})
    assert use('bad').status_code == 410
    result = use(key)
    assert result.json['values'] == values and result.headers['Cache-Control'] == 'no-store'
    assert use(key).status_code == 410


def test_expired_and_missing_base(app, monkeypatch):
    key = link_for(app)
    with app.test_request_context('/'):
        from feedback_system.email_copy import redeem
        db.execute('UPDATE email_copy_links SET expires_ts=0')
        assert redeem(key) is None
        for var in ('APP_BASE_URL', 'VERCEL_PROJECT_PRODUCTION_URL', 'VERCEL_URL'):
            monkeypatch.delenv(var, raising=False)
        html = mailer.code_email('012345', 'student_login', 10)[2]
        assert '012345' in html and 'email-copy' not in html

def test_copy_migration_from_56(tmp_path, monkeypatch):
    import sqlite3
    path = str(tmp_path / 'upgrade.db')
    with monkeypatch.context() as context:
        context.setattr(db, 'MIGRATIONS', [m for m in db.MIGRATIONS if m[0] <= 56])
        db.run_migrations(path)
    db.run_migrations(path)
    db.run_migrations(path)
    with sqlite3.connect(path) as conn:
        assert conn.execute('SELECT COUNT(*) FROM email_copy_links').fetchone()[0] == 0
        assert conn.execute('SELECT COUNT(*) FROM feedback_system_schema_migrations WHERE version=57').fetchone()[0] == 1


def test_vercel_base_and_no_commit_of_pending_changes(app, monkeypatch):
    monkeypatch.delenv('APP_BASE_URL')
    monkeypatch.setenv('VERCEL_PROJECT_PRODUCTION_URL', 'portal.test')
    assert link_for(app)
    with app.test_request_context('/'):
        conn = db.get_db()
        conn.execute('DELETE FROM email_copy_links')
        assert 'email-copy' not in mailer.code_email('123456', 'student_login', 10)[2]
        conn.rollback()
        assert db.query('SELECT COUNT(*) AS n FROM email_copy_links', one=True)['n'] == 1


@pytest.mark.parametrize('base_path,script', [
    ('/tlfeedback/', '/tlfeedback'), ('/tlfeedback', ''), ('', '/tlfeedback'),
])
def test_mounted_email_links(app, monkeypatch, base_path, script):
    from feedback_system.email_copy import email_url
    base = 'https://portal.test' + base_path
    monkeypatch.setenv('APP_BASE_URL', base)
    with app.test_request_context('/', base_url='https://untrusted.test' + script + '/'):
        login = email_url(base, 'auth.hod_login')
        assert login.startswith('https://portal.test/tlfeedback/')
        assert login.count('/tlfeedback/') == 1
        otp = mailer.code_email('012345', 'student_login', 10)[2]
        invitation = mailer.credentials_email('hod', '00123', 'Example', 'Sample-Temp_Only', login)[2]
        assert 'https://portal.test/tlfeedback/email-copy#otp.' in otp
        assert 'https://portal.test/tlfeedback/email-copy#login.' in invitation
