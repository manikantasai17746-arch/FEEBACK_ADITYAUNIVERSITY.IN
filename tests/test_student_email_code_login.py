"""Student sign-in by an e-mailed 6-digit code, with an optional "Trust this device"."""
import re
import sqlite3
import time

import pyotp
import pytest

from feedback_system import authenticator, db, mailer, trusted_devices, verification
from feedback_system.security import hash_password, verify_password
from helpers import token_from

DOMAIN = 'adityauniversity.in'
ROLL = 'ZZEC26CS001'
OTHER = 'ZZEC26CS002'
EMAIL = f'{ROLL.lower()}@{DOMAIN}'
OTHER_EMAIL = f'{OTHER.lower()}@{DOMAIN}'
UNKNOWN_EMAIL = f'nobody-ec-999@{DOMAIN}'


def test_v31_repairs_a_database_stamped_v30_without_the_trusted_device_table(tmp_path):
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


def _ask_for_code(client, email=EMAIL):
    tok = token_from(client, '/student/login')
    return client.post('/student/login/code', data={'student_email': email, '_csrf': tok})


def _verify(client, code, trust=False):
    with client.session_transaction() as s:
        tok = s['token']
    data = {'code': code, '_csrf': tok}
    if trust:
        data['trust_device'] = '1'
    return client.post('/student/login/code/verify', data=data)


def _signed_in(client):
    with client.session_transaction() as s:
        return s.get('role') == 'student' and s.get('uid') is not None


def _sign_in_with_code(client, sent, trust=False, email=EMAIL):
    _ask_for_code(client, email)
    return _verify(client, _code_in(sent[-1]), trust=trust)


def _enroll_student_for_security(app, client, sent):
    _sign_in_with_code(client, sent)
    with app.app_context():
        uid = _uid(ROLL)
        secret = authenticator.begin_enrollment(uid)
        assert authenticator.confirm_enrollment(uid, pyotp.TOTP(secret).now())
        codes = authenticator.regenerate_backup_codes(uid)
        trusted_devices.issue(uid)
    return uid, secret, codes


# --------------------------------------------------------------------- the choice step
def test_typing_a_college_mail_offers_code_or_microsoft(client, sent):
    tok = token_from(client, '/student/login')
    r = client.post('/student/login', data={'student_email': EMAIL, '_csrf': tok})
    html = r.get_data(as_text=True)
    assert r.status_code == 200
    assert 'Email me a 6-digit code' in html and 'Continue with Microsoft' in html
    assert sent == []                      # choosing happens before anything is e-mailed


def test_the_choice_is_the_same_for_an_unknown_mail_id(client, sent):
    tok = token_from(client, '/student/login')
    r = client.post('/student/login', data={'student_email': UNKNOWN_EMAIL, '_csrf': tok})
    assert 'Email me a 6-digit code' in r.get_data(as_text=True)


def test_a_non_college_mail_is_refused_everywhere(client, sent):
    tok = token_from(client, '/student/login')
    for path in ('/student/login', '/student/login/code', '/student/login/microsoft'):
        r = client.post(path, data={'student_email': 'someone@gmail.com', '_csrf': tok})
        assert r.status_code == 200
        assert 'Please enter your college mail ID' in r.get_data(as_text=True)
    assert sent == []


# --------------------------------------------------------------------- sending the code
def test_an_active_student_gets_a_code_at_the_college_mail(client, sent):
    r = _ask_for_code(client)
    html = r.get_data(as_text=True)
    assert r.status_code == 200 and 'id="lpCodeForm"' in html
    assert len(sent) == 1 and sent[0]['to'] == EMAIL
    assert sent[0]['subject'] == 'Your sign-in code'
    assert re.search(r'\d{6}', sent[0]['text'])


def test_unknown_inactive_and_non_student_ids_get_no_mail_but_the_same_page(app, client, sent):
    staff = 'ZZEC-T1'
    with app.app_context():
        db.execute('UPDATE users SET is_active=0 WHERE username=?', (OTHER,))
        if not db.query('SELECT id FROM users WHERE username=?', (staff,), one=True):
            db.execute("INSERT INTO users(role, username, name, password_hash, is_active) "
                       "VALUES('teacher', ?, 'Test Teacher', ?, 1)",
                       (staff, hash_password('unused-pass-1')))
    known = _ask_for_code(client).get_data(as_text=True)
    assert 'If that college mail ID belongs to an active student' in known
    sent.clear()
    for email in (UNKNOWN_EMAIL, OTHER_EMAIL, f'{staff.lower()}@{DOMAIN}'):
        r = _ask_for_code(client, email)
        assert r.status_code == 200
        html = r.get_data(as_text=True)
        assert 'If that college mail ID belongs to an active student' in html
        assert 'ask your department to confirm your roll number is registered' in html
        assert 'id="lpCodeForm"' in html          # the very same next step as for a real student
    assert sent == []


def test_asking_again_within_a_minute_sends_nothing_new_and_says_the_same(client, sent):
    _ask_for_code(client)
    r = _ask_for_code(client)
    assert 'If that college mail ID belongs to an active student' in r.get_data(as_text=True)
    assert len(sent) == 1


def test_code_requests_are_limited_per_mail_id(client, sent):
    for _ in range(5):
        _ask_for_code(client)
    r = _ask_for_code(client)
    assert 'Too many code requests' in r.get_data(as_text=True)


def test_a_mail_failure_does_not_reveal_that_the_id_exists(client, sent, monkeypatch):
    monkeypatch.setattr(mailer, 'send_email', lambda *a, **k: False)
    r = _ask_for_code(client)
    html = r.get_data(as_text=True)
    assert 'If that college mail ID belongs to an active student' in html
    assert 'could not send' not in html.lower()


# --------------------------------------------------------------------- checking the code
def test_the_right_code_signs_the_student_in(app, client, sent):
    r = _sign_in_with_code(client, sent)
    assert r.status_code == 302 and r.headers['Location'].endswith('/student/')
    assert _signed_in(client)
    with app.app_context():
        row = db.query('SELECT email, email_verified FROM users WHERE username=?', (ROLL,), one=True)
    assert row['email'] == EMAIL and row['email_verified'] == 1
    with client.session_transaction() as s:
        assert s.get('auth_setup_until') and s.get('auth_pw_until')   # QR setup needs no 2nd proof


def test_a_wrong_code_does_not_sign_in(client, sent):
    _ask_for_code(client)
    code = _code_in(sent[-1])
    wrong = f'{(int(code) + 1) % 1_000_000:06d}'
    r = _verify(client, wrong)
    assert r.status_code == 200 and 'not correct or has expired' in r.get_data(as_text=True)
    assert not _signed_in(client)


def test_a_code_works_only_once(client, sent):
    _ask_for_code(client)
    code = _code_in(sent[-1])
    assert _verify(client, code).status_code == 302
    client.get('/logout')
    _ask_for_code(client)           # new session, new request (the first code is already spent)
    r = _verify(client, code)
    assert not _signed_in(client) and r.status_code == 200


def test_five_wrong_guesses_destroy_the_code(client, sent):
    _ask_for_code(client)
    code = _code_in(sent[-1])
    wrong = f'{(int(code) + 1) % 1_000_000:06d}'
    for _ in range(verification.MAX_ATTEMPTS):
        _verify(client, wrong)
    assert _verify(client, code).status_code == 200      # even the right code is now dead
    assert not _signed_in(client)


def test_guesses_are_limited_per_mail_id(client, sent):
    _ask_for_code(client)
    code = _code_in(sent[-1])
    wrong = f'{(int(code) + 1) % 1_000_000:06d}'
    for _ in range(10):
        _verify(client, wrong)
    r = _verify(client, code)
    assert 'Too many incorrect codes' in r.get_data(as_text=True)
    assert not _signed_in(client)


def test_a_code_for_one_student_cannot_sign_in_another(client, sent):
    _ask_for_code(client, EMAIL)
    code = _code_in(sent[-1])
    # Same browser now asks for the other student's code; the first student's code is useless.
    _ask_for_code(client, OTHER_EMAIL)
    r = _verify(client, code)
    assert r.status_code == 200 and not _signed_in(client)


def test_verifying_without_a_started_sign_in_goes_back_to_the_start(client, sent):
    r = _verify_without_session(client)
    assert r.status_code == 302 and r.headers['Location'].endswith('/student/login')


def _verify_without_session(client):
    tok = token_from(client, '/student/login')
    return client.post('/student/login/code/verify', data={'code': '123456', '_csrf': tok})


def test_an_expired_code_step_goes_back_to_the_start(client, sent):
    _ask_for_code(client)
    with client.session_transaction() as s:
        s['student_code'] = {**s['student_code'], 'until': int(time.time()) - 1}
    r = _verify(client, _code_in(sent[-1]))
    assert r.status_code == 302 and r.headers['Location'].endswith('/student/login')
    assert not _signed_in(client)


def test_an_e_mail_already_on_another_account_is_refused(app, client, sent):
    with app.app_context():
        admin = db.query("SELECT id FROM users WHERE role='admin' LIMIT 1", one=True)
        db.execute('UPDATE users SET email=? WHERE id=?', (EMAIL, admin['id']))
    try:
        _ask_for_code(client)
        r = _verify(client, _code_in(sent[-1]))
        assert 'linked to another account' in r.get_data(as_text=True)
        assert not _signed_in(client)
    finally:
        with app.app_context():
            db.execute('UPDATE users SET email=NULL WHERE id=?', (admin['id'],))


def test_the_code_step_needs_a_csrf_token(client, sent):
    _ask_for_code(client)
    r = client.post('/student/login/code/verify', data={'code': _code_in(sent[-1])})
    assert r.status_code in (400, 403) and not _signed_in(client)


# --------------------------------------------------------------------- trust this device
def test_no_device_is_trusted_unless_the_box_is_ticked(app, client, sent):
    _sign_in_with_code(client, sent, trust=False)
    assert client.get_cookie(trusted_devices.COOKIE_NAME, path='/student') is None
    with app.app_context():
        assert trusted_devices.count(_uid(ROLL)) == 0


def test_the_box_is_unticked_by_default_and_warns_about_shared_computers(client, sent):
    html = _ask_for_code(client).get_data(as_text=True)
    box = re.search(r'<input type="checkbox" name="trust_device"[^>]*>', html).group(0)
    assert 'checked' not in box
    assert 'own phone or laptop' in html


def test_a_trusted_device_skips_the_code_next_time(app, client, sent):
    r = _sign_in_with_code(client, sent, trust=True)
    cookie = r.headers.get_all('Set-Cookie')
    device = [c for c in cookie if c.startswith(trusted_devices.COOKIE_NAME + '=')]
    assert device and 'HttpOnly' in device[0] and 'Path=/student' in device[0]
    assert 'SameSite=Lax' in device[0]
    client.get('/logout')
    sent.clear()
    tok = token_from(client, '/student/login')
    r = client.post('/student/login', data={'student_email': EMAIL, '_csrf': tok})
    assert r.status_code == 302 and r.headers['Location'].endswith('/student/')
    assert _signed_in(client) and sent == []
    with app.app_context():
        action = db.query("SELECT action FROM audit_log WHERE action='user.trusted_device_login' "
                          "ORDER BY id DESC LIMIT 1", one=True)
    assert action is not None


def test_only_a_hash_of_the_token_is_stored(app, client, sent):
    r = _sign_in_with_code(client, sent, trust=True)
    token = re.search(trusted_devices.COOKIE_NAME + r'=([^;]+)', r.headers['Set-Cookie']).group(1)
    with app.app_context():
        rows = db.query('SELECT * FROM student_trusted_devices WHERE user_id=?', (_uid(ROLL),))
    assert len(rows) == 1 and token not in rows[0]['token_hash']
    assert rows[0]['token_hash'] == trusted_devices._hash(token)
    assert int(rows[0]['expires_ts']) - int(rows[0]['created_ts']) == trusted_devices.TTL_SECONDS


def test_a_trusted_device_does_not_sign_in_a_different_student(client, sent):
    _sign_in_with_code(client, sent, trust=True)
    client.get('/logout')
    tok = token_from(client, '/student/login')
    r = client.post('/student/login', data={'student_email': OTHER_EMAIL, '_csrf': tok})
    assert r.status_code == 200 and 'Email me a 6-digit code' in r.get_data(as_text=True)
    assert not _signed_in(client)


def test_an_expired_trusted_device_asks_for_a_code_again(app, client, sent):
    _sign_in_with_code(client, sent, trust=True)
    client.get('/logout')
    with app.app_context():
        db.execute('UPDATE student_trusted_devices SET expires_ts=? WHERE user_id=?',
                   (int(time.time()) - 1, _uid(ROLL)))
    tok = token_from(client, '/student/login')
    r = client.post('/student/login', data={'student_email': EMAIL, '_csrf': tok})
    assert r.status_code == 200 and not _signed_in(client)


def test_a_deactivated_student_cannot_use_a_trusted_device(app, client, sent):
    _sign_in_with_code(client, sent, trust=True)
    client.get('/logout')
    with app.app_context():
        db.execute('UPDATE users SET is_active=0 WHERE username=?', (ROLL,))
    tok = token_from(client, '/student/login')
    r = client.post('/student/login', data={'student_email': EMAIL, '_csrf': tok})
    assert r.status_code == 200 and not _signed_in(client)


def test_a_forged_device_cookie_is_ignored(client, sent):
    client.set_cookie(trusted_devices.COOKIE_NAME, 'not-a-real-token', path='/student')
    tok = token_from(client, '/student/login')
    r = client.post('/student/login', data={'student_email': EMAIL, '_csrf': tok})
    assert r.status_code == 200 and not _signed_in(client)


def test_a_student_can_remove_all_trusted_devices(app, client, sent):
    _sign_in_with_code(client, sent, trust=True)
    page = client.get('/account/security').get_data(as_text=True)
    assert 'Trusted devices' in page and 'Remove all trusted devices' in page
    with client.session_transaction() as s:
        tok = s['token']
    r = client.post('/student/devices/forget', data={'_csrf': tok})
    assert r.status_code == 302
    with app.app_context():
        assert trusted_devices.count(_uid(ROLL)) == 0
    client.get('/logout')
    tok = token_from(client, '/student/login')
    r = client.post('/student/login', data={'student_email': EMAIL, '_csrf': tok})
    assert r.status_code == 200 and not _signed_in(client)


def test_resetting_the_authenticator_removes_trusted_devices(app, client, sent):
    _sign_in_with_code(client, sent, trust=True)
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
    _sign_in_with_code(client, sent, trust=False)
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
    _sign_in_with_code(client, sent)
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
def test_the_microsoft_button_and_mail_toggle_are_still_on_the_default_page(client, sent):
    html = client.get('/student/login').get_data(as_text=True)
    assert 'id="lpStudentMicrosoft"' in html and 'id="lpMailForm"' in html
    assert 'name="trust_device"' not in html
