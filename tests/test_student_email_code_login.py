"""Independent college email login and ongoing account recovery coverage."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import re
import sqlite3
import time

import pyotp
import pytest

from feedback_system import authenticator, db, mailer, trusted_devices, verification
from feedback_system.security import hash_password, verify_password
from helpers import login_student, logout, token_from

DOMAIN = 'adityauniversity.in'
ROLL = 'ZZEC26CS001'
OTHER = 'ZZEC26CS002'
EMAIL = f'{ROLL.lower()}@{DOMAIN}'
OTHER_EMAIL = f'{OTHER.lower()}@{DOMAIN}'
UNKNOWN_EMAIL = f'nobody-ec-999@{DOMAIN}'


def test_v31_repairs_a_database_stamped_v30_without_the_trusted_device_table(tmp_path, monkeypatch):
    # This minimal fixture represents only the v30-to-v31 repair.
    monkeypatch.setattr(db, 'MIGRATIONS', [m for m in db.MIGRATIONS if m[0] <= 31])
    path = tmp_path / 'stamped-v30.db'
    with sqlite3.connect(path) as conn:
        conn.execute(
            'CREATE TABLE feedback_system_schema_migrations '
            '(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL '
            'DEFAULT CURRENT_TIMESTAMP)')
        conn.execute('INSERT INTO feedback_system_schema_migrations(version) VALUES(30)')

    db.run_migrations(str(path))

    with sqlite3.connect(path) as conn:
        table = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name='student_trusted_devices'").fetchone()
        index = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index' "
            "AND name='ix_trusted_devices_user'").fetchone()
        version = conn.execute(
            'SELECT MAX(version) FROM feedback_system_schema_migrations').fetchone()[0]
    assert table is not None
    assert index is not None
    assert version == 31


def _uid(roll):
    return db.query('SELECT id FROM users WHERE username=?', (roll,), one=True)['id']


@pytest.fixture()
def sent(app, monkeypatch):
    """Two active students; e-mail is recorded instead of sent; limits and codes start clean."""
    box = []

    def fake_send(to, subject, text, html=None, attachments=None):
        box.append({'to': to, 'subject': subject, 'text': text})
        return True

    monkeypatch.setattr(mailer, 'send_email', fake_send)
    with app.app_context():
        for roll in (ROLL, OTHER):
            if not db.query('SELECT id FROM users WHERE username=?', (roll,), one=True):
                db.execute("INSERT INTO users(role, username, name, roll, password_hash, is_active) "
                           "VALUES('student', ?, 'Test Student', ?, ?, 1)",
                           (roll, roll, hash_password('unused-pass-1')))
            db.execute('UPDATE users SET email=NULL, email_verified=0, is_active=1 '
                       'WHERE username=?', (roll,))
            uid = _uid(roll)
            db.execute('DELETE FROM email_codes WHERE user_id=?', (uid,))
            db.execute('DELETE FROM student_trusted_devices WHERE user_id=?', (uid,))
            db.execute('DELETE FROM student_backup_codes WHERE user_id=?', (uid,))
            db.execute('DELETE FROM student_authenticators WHERE user_id=?', (uid,))
        db.execute('DELETE FROM login_attempts')
    yield box


def _code_in(mail):
    m = re.search(r'\n\s+(\d{6})\n', mail['text'])
    assert m, mail['text']
    return m.group(1)


def test_old_email_code_and_trusted_cookie_cannot_start_sessions(app, client, sent):
    with app.app_context():
        uid = _uid(ROLL)
        cookie = trusted_devices.issue(uid)
        code = verification.issue(uid, 'student_login', EMAIL)
    client.set_cookie(trusted_devices.COOKIE_NAME, cookie)
    csrf = token_from(client, '/student/login')
    client.post('/student/login', data={'student_email': EMAIL, '_csrf': csrf})
    result = client.post('/student/login/code/verify', data={'code': code, '_csrf': csrf})
    assert result.status_code == 302
    assert not sent
    with client.session_transaction() as session:
        assert 'uid' not in session


def _send(client, email=EMAIL):
    return client.post('/student/login/code', data={'student_email': email,
                       '_csrf': token_from(client, '/student/login')})


def _verify(client, code):
    with client.session_transaction() as state:
        csrf = state['token']
    return client.post('/student/login/code/verify', data={'code': code, '_csrf': csrf})


def test_email_login_preserves_microsoft_binding_and_rotates_session(app, client, sent):
    with app.app_context():
        db.execute('UPDATE users SET microsoft_identity=?, microsoft_provisioned_roll=roll WHERE username=?',
                   ('test-tenant/test-object', ROLL))
    _send(client)
    _send(client)
    assert len(sent) == 1 and sent[0]['to'] == EMAIL
    with client.session_transaction() as state:
        token = state['token']
    assert _verify(client, _code_in(sent[0])).location.endswith('/student/')
    with client.session_transaction() as state:
        assert state['role'] == 'student' and state['token'] != token
        assert 'student_code' not in state and 'feedback_code_ok' not in state
    with app.app_context():
        row = db.query('SELECT * FROM users WHERE username=?', (ROLL,), one=True)
        assert row['email'] == EMAIL and row['email_verified'] == 1
        assert row['microsoft_identity'] == 'test-tenant/test-object'


@pytest.mark.parametrize('email', [UNKNOWN_EMAIL, 'wrong@gmail.com', 'admin@college.edu'])
def test_invalid_addresses_receive_no_mail(client, sent, email):
    assert _send(client, email).status_code == 200
    assert not sent


def test_otp_checks_current_roster_and_address(app, client, sent):
    _send(client)
    with app.app_context():
        db.execute('UPDATE users SET is_active=0 WHERE username=?', (ROLL,))
    assert _verify(client, _code_in(sent[0])).status_code == 200
    _send(client)
    with app.app_context():
        db.execute('UPDATE users SET email=? WHERE username=?', (EMAIL, OTHER))
        db.execute('UPDATE users SET is_active=1 WHERE username=?', (ROLL,))
    assert _verify(client, _code_in(sent[0])).status_code == 200
    assert len(sent) == 1
    with client.session_transaction() as state:
        assert 'uid' not in state


def test_five_wrong_attempts_and_expiry(app, client, sent):
    _send(client)
    code = _code_in(sent[0])
    wrong = f'{(int(code) + 1) % 1000000:06d}'
    for _ in range(5):
        assert _verify(client, wrong).status_code == 200
    assert _verify(client, code).status_code == 200
    _send(client, OTHER_EMAIL)
    with app.app_context():
        db.execute('UPDATE email_codes SET expires_ts=0 WHERE user_id=?', (_uid(OTHER),))
    assert _verify(client, _code_in(sent[-1])).status_code == 200
    with client.session_transaction() as state:
        assert 'uid' not in state


def test_shared_wifi_students_sign_in_concurrently(app, sent):
    gate = Barrier(2)
    def login(email):
        browser = app.test_client()
        browser.environ_base['REMOTE_ADDR'] = '192.0.2.12'
        _send(browser, email)
        gate.wait(timeout=15)
        code = _code_in(next(m for m in sent if m['to'] == email))
        assert _verify(browser, code).location.endswith('/student/')
        with browser.session_transaction() as state:
            return state['uid']
    with ThreadPoolExecutor(2) as pool:
        ids = list(pool.map(login, [EMAIL, OTHER_EMAIL]))
    with app.app_context():
        assert ids == [_uid(ROLL), _uid(OTHER)]


def test_simultaneous_verification_consumes_code_once(app, client, sent):
    _send(client)
    name = app.config['SESSION_COOKIE_NAME']
    cookie = client.get_cookie(name).value
    gate = Barrier(2)
    def attempt(_):
        browser = app.test_client()
        browser.set_cookie(name, cookie)
        gate.wait(timeout=15)
        _verify(browser, _code_in(sent[0]))
        with browser.session_transaction() as state:
            return 'uid' in state
    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(attempt, range(2))) == 1


def test_otp_requires_csrf_and_matching_browser(app, client, sent):
    assert client.post('/student/login/code', data={'student_email': EMAIL}).status_code == 400
    _send(client)
    code = _code_in(sent[0])
    assert client.post('/student/login/code/verify', data={'code': code}).status_code == 400
    other = app.test_client()
    _send(other)
    assert _verify(other, code).status_code == 200
    assert _verify(client, code).status_code == 302


def test_concurrent_code_requests_send_only_once(app, sent):
    gate = Barrier(2)

    def start(_):
        browser = app.test_client()
        gate.wait(timeout=15)
        return _send(browser).status_code

    with ThreadPoolExecutor(2) as pool:
        assert list(pool.map(start, range(2))) == [200, 200]
    assert len(sent) == 1


def test_delivery_failure_discards_only_the_failed_code(app, client, sent, monkeypatch):
    monkeypatch.setattr(mailer, 'send_email', lambda *args: False)
    assert _send(client).status_code == 200
    with app.app_context():
        assert verification.pending(_uid(ROLL), 'student_login') is None


def test_address_throttle_does_not_block_wifi_peer(app, client, sent):
    from feedback_system.security import login_locked
    for _ in range(6):
        _send(client)
    with app.app_context():
        assert login_locked('student-otp-send-address:' + EMAIL) > 0
    peer = app.test_client()
    _send(peer, OTHER_EMAIL)
    assert sent[-1]['to'] == OTHER_EMAIL
    assert _verify(peer, _code_in(sent[-1])).location.endswith('/student/')


def _enroll_student_for_security(app, client, sent):
    login_student(client, ROLL)
    with app.app_context():
        uid = _uid(ROLL)
        secret = authenticator.begin_enrollment(uid)
        assert authenticator.confirm_enrollment(uid, pyotp.TOTP(secret).now())
        codes = authenticator.regenerate_backup_codes(uid)
        trusted_devices.issue(uid)
    return uid, secret, codes


def test_a_student_can_remove_all_trusted_devices(app, client, sent):
    login_student(client, ROLL)
    with app.app_context():
        trusted_devices.issue(_uid(ROLL))
    page = client.get('/account/security').get_data(as_text=True)
    assert 'Trusted devices' in page and 'Remove all trusted devices' in page
    with client.session_transaction() as s:
        tok = s['token']
    r = client.post('/student/devices/forget', data={'_csrf': tok})
    assert r.status_code == 302
    with app.app_context():
        assert trusted_devices.count(_uid(ROLL)) == 0
    logout(client)
    tok = token_from(client, '/student/login')
    r = client.post('/student/login', data={'student_email': EMAIL, '_csrf': tok})
    assert r.status_code == 302
    with client.session_transaction() as state:
        assert 'uid' not in state


def test_resetting_the_authenticator_removes_trusted_devices(app, client, sent):
    login_student(client, ROLL)
    with app.app_context():
        trusted_devices.issue(_uid(ROLL))
    with app.app_context():
        assert trusted_devices.count(_uid(ROLL)) == 1
        authenticator.remove_authenticator(_uid(ROLL))
        assert trusted_devices.count(_uid(ROLL)) == 0


def test_a_student_keeps_at_most_five_trusted_devices(app, sent):
    with app.app_context():
        uid = _uid(ROLL)
        for _ in range(trusted_devices.MAX_DEVICES + 2):
            trusted_devices.issue(uid)
        assert trusted_devices.count(uid) == trusted_devices.MAX_DEVICES


def test_the_security_page_hides_the_section_when_no_device_is_trusted(client, sent):
    login_student(client, ROLL)
    assert 'Trusted devices' not in client.get('/account/security').get_data(as_text=True)


def test_student_can_replace_authenticator_after_current_code_and_reenroll(app, client, sent):
    uid, old_secret, old_codes = _enroll_student_for_security(app, client, sent)
    assert len(old_codes) == authenticator.BACKUP_CODE_COUNT
    with app.app_context():
        assert trusted_devices.count(uid) == 1
        db.execute('UPDATE users SET must_change_password=1 WHERE id=?', (uid,))
    page = client.get('/account/security').get_data(as_text=True)
    assert 'Change authenticator app' in page
    with client.session_transaction() as s:
        token = s['token']

    r = client.post('/setup/authenticator/replace', data={
        '_csrf': token,
        'code': pyotp.TOTP(old_secret).at(int(time.time()) + authenticator.TOTP_STEP_SECONDS)})
    assert r.status_code == 302 and r.headers['Location'].endswith('/setup/authenticator')
    with app.app_context():
        new_secret = authenticator.pending_secret(uid)
        assert new_secret and new_secret != old_secret
        assert not authenticator.is_active(uid)
        assert authenticator.needs_reenrollment(uid)
        assert authenticator.backup_codes_remaining(uid) == 0
        assert trusted_devices.count(uid) == 0
    assert any('changed' in mail['subject'].lower() for mail in sent)

    setup = client.get('/setup/authenticator').get_data(as_text=True)
    assert 'setup-key' in setup and 'Email me a code' not in setup
    r = client.post('/setup/authenticator/confirm', data={
        '_csrf': token, 'code': pyotp.TOTP(new_secret).now()})
    assert r.status_code == 200
    with app.app_context():
        assert authenticator.is_active(uid)
        assert not authenticator.needs_reenrollment(uid)
        assert authenticator.backup_codes_remaining(uid) == authenticator.BACKUP_CODE_COUNT


def test_replacement_encryption_failure_keeps_the_current_authenticator(app, client, sent,
                                                                       monkeypatch):
    uid, old_secret, _codes = _enroll_student_for_security(app, client, sent)
    code = pyotp.TOTP(old_secret).at(
        int(time.time()) + authenticator.TOTP_STEP_SECONDS)
    with client.session_transaction() as s:
        token = s['token']

    def fail_encryption(_secret):
        raise authenticator.AuthenticatorConfigError('test encryption failure')

    monkeypatch.setattr(authenticator, 'encrypt_secret', fail_encryption)
    response = client.post('/setup/authenticator/replace',
                           data={'_csrf': token, 'code': code})
    assert response.status_code == 302 and '/account/security' in response.headers['Location']
    with app.app_context():
        assert authenticator.is_active(uid)
        assert not authenticator.needs_reenrollment(uid)
        assert authenticator.backup_codes_remaining(uid) == authenticator.BACKUP_CODE_COUNT
        assert trusted_devices.count(uid) == 1


def test_lost_device_reset_still_stages_reenrollment(app, client, sent):
    uid, old_secret, _codes = _enroll_student_for_security(app, client, sent)
    with app.app_context():
        assert authenticator.apply_lost_device_reset(uid)
        new_secret = authenticator.pending_secret(uid)
        assert new_secret and new_secret != old_secret
        assert not authenticator.is_active(uid)
        assert authenticator.needs_reenrollment(uid)
        assert authenticator.backup_codes_remaining(uid) == 0
        assert trusted_devices.count(uid) == 0


def test_student_backup_code_lost_device_recovery_needs_no_password(app, client, sent):
    uid, _old_secret, codes = _enroll_student_for_security(app, client, sent)
    with app.app_context():
        old_hash = db.query('SELECT password_hash FROM users WHERE id=?', (uid,), one=True)[
            'password_hash']

    recovery = app.test_client()
    page = recovery.get('/lost-phone')
    assert b'id="password-field" hidden' in page.data
    password_field = re.search(rb'<input type="password" id="password"[^>]*>', page.data)
    assert password_field and b'disabled' in password_field.group(0)
    assert b'required' not in password_field.group(0)
    response = recovery.post('/lost-phone', data={
        '_csrf': token_from(recovery, '/lost-phone'),
        'role': 'student',
        'ident': ROLL,
        'code': codes[0],
    })
    assert response.status_code == 302 and '/student/login' in response.headers['Location']
    with app.app_context():
        assert authenticator.needs_reenrollment(uid)
        assert db.query('SELECT password_hash FROM users WHERE id=?', (uid,), one=True)[
            'password_hash'] == old_hash


def test_student_emailed_lost_device_recovery_does_not_set_a_password(app, client, sent):
    uid, _old_secret, _codes = _enroll_student_for_security(app, client, sent)
    with app.app_context():
        old_hash = db.query('SELECT password_hash FROM users WHERE id=?', (uid,), one=True)[
            'password_hash']
    sent.clear()

    response = client.post('/lost-phone/no-codes', data={
        '_csrf': token_from(client, '/lost-phone/no-codes'),
        'role': 'student',
        'ident': ROLL,
    })
    assert response.status_code == 302 and '/lost-phone/no-codes/verify' in response.headers['Location']
    assert len(sent) == 1 and sent[0]['to'] == EMAIL
    page = client.get('/lost-phone/no-codes/verify')
    assert b'New password' not in page.data
    response = client.post('/lost-phone/no-codes/verify', data={
        '_csrf': token_from(client, '/lost-phone/no-codes/verify'),
        'code': _code_in(sent[0]),
    })
    assert response.status_code == 302 and '/student/login' in response.headers['Location']
    with app.app_context():
        assert authenticator.needs_reenrollment(uid)
        assert db.query('SELECT password_hash FROM users WHERE id=?', (uid,), one=True)[
            'password_hash'] == old_hash


def test_student_microsoft_lost_device_recovery_does_not_set_a_password(app, client, sent):
    uid, _old_secret, _codes = _enroll_student_for_security(app, client, sent)
    with app.app_context():
        old_hash = db.query('SELECT password_hash FROM users WHERE id=?', (uid,), one=True)[
            'password_hash']
    with client.session_transaction() as state:
        state['recov_proof'] = {
            'uid': uid,
            'role': 'student',
            'ident': ROLL,
            'method': 'microsoft',
            'exp': int(time.time()) + 600,
        }

    page = client.get('/lost-phone/sso/finish')
    assert b'New password' not in page.data
    response = client.post('/lost-phone/sso/finish', data={
        '_csrf': token_from(client, '/lost-phone/sso/finish'),
    })
    assert response.status_code == 302 and '/student/login' in response.headers['Location']
    with app.app_context():
        assert authenticator.needs_reenrollment(uid)
        assert db.query('SELECT password_hash FROM users WHERE id=?', (uid,), one=True)[
            'password_hash'] == old_hash


def test_staff_lost_device_recovery_still_requests_a_password(client):
    page = client.get('/lost-phone?role=hod')
    assert b'Current password' in page.data


def test_authenticator_replacement_rejects_backup_and_wrong_codes_without_changes(app, client, sent):
    uid, old_secret, codes = _enroll_student_for_security(app, client, sent)
    next_code = pyotp.TOTP(old_secret).at(
        int(time.time()) + authenticator.TOTP_STEP_SECONDS)
    wrong = f'{(int(next_code) + 1) % 1_000_000:06d}'
    with client.session_transaction() as s:
        token = s['token']

    for code in (codes[0], wrong):
        response = client.post('/setup/authenticator/replace',
                               data={'_csrf': token, 'code': code})
        assert response.status_code == 302
        with app.app_context():
            assert authenticator.is_active(uid)
            assert not authenticator.needs_reenrollment(uid)
            assert authenticator.backup_codes_remaining(uid) == authenticator.BACKUP_CODE_COUNT
            row = db.query('SELECT secret_enc FROM student_authenticators WHERE user_id=?',
                           (uid,), one=True)
            assert authenticator.decrypt_secret(row['secret_enc']) == old_secret
            assert trusted_devices.count(uid) == 1


def test_non_student_cannot_use_student_authenticator_replacement_route(app, client):
    with app.app_context():
        uid = db.execute_returning_id(
            """INSERT INTO users(role, username, name, password_hash, is_active,
                                 onboarding_complete, first_login_complete, email_verified)
               VALUES('dean', 'REPLACE-TEST-DEAN', 'Test Dean', 'unused', 1, 1, 1, 1)""")
    with client.session_transaction() as s:
        s['uid'] = uid
        s['role'] = 'dean'
        s['token'] = s.get('token') or 'csrf-token'
    response = client.post('/setup/authenticator/replace',
                           data={'_csrf': 'csrf-token', 'code': '123456'})
    assert response.status_code == 403


def test_student_password_change_redirects_to_security_without_changing_password(app, client, sent):
    login_student(client, ROLL)
    with app.app_context():
        uid = _uid(ROLL)
        old_hash = db.query('SELECT password_hash FROM users WHERE id=?', (uid,), one=True)[
            'password_hash']
    page = client.get('/account/security')
    assert b'>Password</a>' not in page.data
    assert b'>Security</a>' in page.data
    with client.session_transaction() as s:
        token = s['token']

    response = client.get('/change-password', follow_redirects=False)
    assert response.status_code == 302 and '/account/security' in response.headers['Location']
    response = client.post('/change-password', data={
        '_csrf': token, 'current_password': 'unused-pass-1',
        'new_password': 'Changed-pass-2', 'confirm_password': 'Changed-pass-2'},
        follow_redirects=False)
    assert response.status_code == 302 and '/account/security' in response.headers['Location']
    with app.app_context():
        new_hash = db.query('SELECT password_hash FROM users WHERE id=?', (uid,), one=True)[
            'password_hash']
    assert new_hash == old_hash


def test_staff_password_change_remains_available(app, client):
    with app.app_context():
        uid = db.execute_returning_id(
            """INSERT INTO users(role, username, name, password_hash, is_active,
                                 onboarding_complete, first_login_complete, email_verified)
               VALUES('admin', 'replace-test-admin', 'Test Admin', ?, 1, 1, 1, 1)""",
            (hash_password('Staff-pass-1'),))
    with client.session_transaction() as s:
        s['uid'] = uid
        s['role'] = 'admin'
        s['token'] = 'staff-csrf-token'

    page = client.get('/change-password')
    assert page.status_code == 200 and b'Password</a>' in page.data
    response = client.post('/change-password', data={
        '_csrf': 'staff-csrf-token', 'current_password': 'Staff-pass-1',
        'new_password': 'Staff-pass-2', 'confirm_password': 'Staff-pass-2'})
    assert response.status_code == 302
    with app.app_context():
        password_hash = db.query('SELECT password_hash FROM users WHERE id=?',
                                 (uid,), one=True)['password_hash']
    assert verify_password(password_hash, 'Staff-pass-2')


# --------------------------------------------------------------------- unchanged behaviour
def test_microsoft_is_primary_and_otp_is_secondary(client, sent):
    html = client.get('/student/login').get_data(as_text=True)
    assert 'Continue with Microsoft' in html
    assert html.index('Continue with Microsoft') < html.index('Try another way')
    assert '/student/login/code' in html

def test_feedback_email_is_bound_to_session_and_verified_recipient(app, client, sent):
    _enroll_student_for_security(app, client, sent)
    path = '/student/verify-code'
    csrf = token_from(client, path)
    target = '/student/form/69'
    data = {'action': 'send_email', 'email': OTHER_EMAIL, 'next': target, '_csrf': csrf}
    assert client.post(path, data=dict(data, _csrf='bad')).status_code in (400, 403)
    assert not sent
    response = client.post(path, data=data)
    assert b'Enter your email code' in response.data
    assert [m['to'] for m in sent] == [EMAIL]
    code = _code_in(sent[0])
    client.post(path, data=data)
    assert len(sent) == 1
    with client.session_transaction() as state:
        assert not state.get('feedback_code_ok')
    peer = app.test_client()
    login_student(peer, ROLL)
    data.update(action='verify_email', code=code)
    peer.post(path, data=dict(data, _csrf=token_from(peer, path)))
    with peer.session_transaction() as state:
        assert not state.get('feedback_code_ok')
    assert client.post(path, data=data).location == target
    with client.session_transaction() as state:
        assert state['feedback_code_ok']
    with app.app_context():
        assert verification.pending(_uid(ROLL), verification.STUDENT_FEEDBACK) is None
    logout(client)
    with client.session_transaction() as state:
        assert not state.get('feedback_code_ok')


def test_feedback_email_rechecks_address_and_expires(app, client, sent):
    uid, _, _ = _enroll_student_for_security(app, client, sent)
    path = '/student/verify-code'
    data = {'action': 'send_email', '_csrf': token_from(client, path)}
    client.post(path, data=data)
    data.update(action='verify_email', code=_code_in(sent[0]))
    with app.app_context():
        db.execute('UPDATE users SET email_verified=0 WHERE id=?', (uid,))
    client.post(path, data=data)
    with client.session_transaction() as state:
        assert not state.get('feedback_code_ok')
    with app.app_context():
        db.execute('UPDATE users SET email_verified=1 WHERE id=?', (uid,))
        db.execute('UPDATE email_codes SET expires_ts=0 WHERE user_id=? AND purpose=?',
                   (uid, verification.STUDENT_FEEDBACK))
    client.post(path, data=data)
    with client.session_transaction() as state:
        assert not state.get('feedback_code_ok')


def test_direct_reset_removes_the_authenticator_without_a_code_when_mails_are_off(
        app, client, sent, monkeypatch):
    monkeypatch.setenv('STUDENT_MAILS', 'off')
    uid, _secret, _codes = _enroll_student_for_security(app, client, sent)
    page = client.get('/account/security').get_data(as_text=True)
    assert 'student-direct-reset' in page and 'Reset authenticator' in page
    with client.session_transaction() as s:
        token = s['token']
    r = client.post('/setup/authenticator/reset', data={'_csrf': token})
    assert r.status_code == 302 and r.headers['Location'].endswith('/setup/authenticator')
    with app.app_context():
        assert not authenticator.is_active(uid)
        assert authenticator.needs_reenrollment(uid)
        assert authenticator.backup_codes_remaining(uid) == 0
        assert trusted_devices.count(uid) == 0
        assert db.query("SELECT 1 FROM audit_log WHERE action='user.authenticator_reset_direct' "
                        "AND entity_id=?", (uid,), one=True)
    assert sent == []                                   # no e-mail of any kind
    # no setup key is shown until the student signs in with Microsoft again
    nxt = client.get('/setup/authenticator')
    assert nxt.status_code == 302 and 'reauth=1' in nxt.headers['Location']


def test_direct_reset_is_refused_while_student_mails_are_on(app, client, sent, monkeypatch):
    monkeypatch.setenv('STUDENT_MAILS', 'on')
    uid, _secret, _codes = _enroll_student_for_security(app, client, sent)
    with client.session_transaction() as s:
        token = s['token']
    r = client.post('/setup/authenticator/reset', data={'_csrf': token})
    assert r.status_code == 302 and '/account/security' in r.headers['Location']
    with app.app_context():
        assert authenticator.is_active(uid)
        assert authenticator.backup_codes_remaining(uid) == authenticator.BACKUP_CODE_COUNT
