"""Students sign in with their college Microsoft account only (no roll number / password)."""
from urllib.parse import parse_qs, urlparse
from unittest import mock

import pytest

from feedback_system import db, sso
from feedback_system.security import hash_password
from helpers import microsoft_claims, token_from

TENANT = '11111111-2222-3333-4444-555555555555'
MID = 'microsoft-client-id'
ROLL = 'ZZMS26CS001'
DOMAIN = 'adityauniversity.in'


@pytest.fixture()
def ms_env(app, monkeypatch):
    monkeypatch.setenv('MICROSOFT_CLIENT_ID', MID)
    monkeypatch.setenv('MICROSOFT_CLIENT_SECRET', 'm-secret')
    monkeypatch.setenv('MICROSOFT_TENANT_ID', TENANT)
    with app.app_context():
        if not db.query("SELECT id FROM users WHERE username=?", (ROLL,), one=True):
            db.execute("INSERT INTO users(role, username, name, roll, password_hash, is_active) "
                       "VALUES('student', ?, 'Test Student', ?, ?, 1)",
                       (ROLL, ROLL, hash_password('unused-pass-1')))
        ident = sso.student_identity(microsoft_claims(f"{ROLL}@{DOMAIN}", "", MID, TENANT))
        db.execute("UPDATE users SET microsoft_identity=?, microsoft_provisioned_roll=roll, email=?, email_verified=1, is_active=1 WHERE username=?",
                   (ident, f'{ROLL.lower()}@{DOMAIN}', ROLL))
    yield


def _start(client):
    r = client.get('/student/sso/start')
    assert r.status_code == 302
    loc = r.headers['Location']
    assert loc.startswith(f'https://login.microsoftonline.com/{TENANT}/oauth2/v2.0/authorize')
    return parse_qs(urlparse(loc).query)


def _callback(client, email, state, *, extra=None):
    with client.session_transaction() as s:
        nonce = s['student_sso']['nonce']
    claims = microsoft_claims(email, nonce, MID, TENANT)
    with mock.patch.object(sso, 'fetch_claims', return_value=claims):
        return client.get('/student/sso/callback',
                          query_string={'state': state, 'code': 'abc', **(extra or {})})


def test_student_login_page_offers_only_microsoft(client, ms_env):
    html = client.get('/student/login').get_data(as_text=True)
    assert 'Continue with Microsoft' in html
    assert 'name="roll"' not in html
    assert 'lp_stu_pw' not in html
    assert 'Scan ID Card' not in html


def test_posting_a_roll_and_password_no_longer_logs_in(client, ms_env):
    r = client.post('/student/login', data={'roll': ROLL, 'password': 'unused-pass-1',
                                        '_csrf': token_from(client, '/student/login')})
    assert r.status_code == 302 and r.headers['Location'].endswith('/student/login')
    assert client.get('/student/').status_code == 302
    assert '/student/login' in client.get('/student/').headers['Location']


def test_scan_login_is_retired(client, ms_env):
    r = client.post('/scan-login', data={'code': ROLL, '_csrf': token_from(client, '/student/login')})
    assert r.get_json()['ok'] is False


def test_start_sends_the_student_to_the_college_tenant(client, ms_env):
    q = _start(client)
    assert q['client_id'] == [MID]
    assert q['redirect_uri'][0].endswith('/student/sso/callback')


def test_start_refuses_when_the_tenant_is_not_configured(client, ms_env, monkeypatch):
    monkeypatch.delenv('MICROSOFT_TENANT_ID')
    r = client.get('/student/sso/start')
    assert r.status_code == 302 and r.headers['Location'].endswith('/student/login')


def test_college_email_signs_the_existing_student_in(app, client, ms_env):
    state = _start(client)['state'][0]
    r = _callback(client, f'{ROLL.lower()}@{DOMAIN}', state)
    assert r.status_code == 302 and r.headers['Location'].endswith('/student/')
    with client.session_transaction() as s:
        assert s['role'] == 'student'
    with app.app_context():
        row = db.query("SELECT email, email_verified FROM users WHERE username=?", (ROLL,), one=True)
    assert row['email'] == f'{ROLL.lower()}@{DOMAIN}' and row['email_verified'] == 1


def test_signing_in_again_after_logout_works(client, ms_env):
    state = _start(client)['state'][0]
    assert _callback(client, f'{ROLL.lower()}@{DOMAIN}', state).status_code == 302
    client.post('/logout', data={'_csrf': token_from(client, '/student/')})
    with client.session_transaction() as s:
        assert 'uid' not in s
    state = _start(client)['state'][0]
    assert _callback(client, f'{ROLL.lower()}@{DOMAIN}', state).status_code == 302
    with client.session_transaction() as s:
        assert s['role'] == 'student'


def test_an_unknown_roll_number_is_refused_and_no_account_is_created(app, client, ms_env):
    state = _start(client)['state'][0]
    r = _callback(client, f'nobody999@{DOMAIN}', state)
    assert r.headers['Location'].endswith('/student/login')
    html = client.get(r.headers['Location']).get_data(as_text=True)
    assert 'No active student record is linked to this Microsoft account.' in html
    assert 'Please contact your department' in html
    with client.session_transaction() as s:
        assert 'uid' not in s
    with app.app_context():
        assert db.query("SELECT id FROM users WHERE UPPER(username)='NOBODY999'", one=True) is None


def test_an_inactive_student_is_refused(app, client, ms_env):
    with app.app_context():
        db.execute("UPDATE users SET is_active=0 WHERE username=?", (ROLL,))
    state = _start(client)['state'][0]
    r = _callback(client, f'{ROLL.lower()}@{DOMAIN}', state)
    assert r.headers['Location'].endswith('/student/login')
    with client.session_transaction() as s:
        assert 'uid' not in s


def test_a_non_college_email_is_refused(client, ms_env):
    state = _start(client)['state'][0]
    r = _callback(client, f'{ROLL.lower()}@gmail.com', state)
    assert r.headers['Location'].endswith('/student/login')
    with client.session_transaction() as s:
        assert 'uid' not in s


def test_a_wrong_state_is_refused(client, ms_env):
    _start(client)
    r = _callback(client, f'{ROLL.lower()}@{DOMAIN}', 'forged-state')
    assert r.headers['Location'].endswith('/student/login')
    with client.session_transaction() as s:
        assert 'uid' not in s


def test_a_token_from_another_tenant_is_refused(client, ms_env):
    state = _start(client)['state'][0]
    with client.session_transaction() as s:
        nonce = s['student_sso']['nonce']
    claims = {'aud': MID, 'nonce': nonce, 'email': f'{ROLL.lower()}@{DOMAIN}',
              'tid': '99999999-2222-3333-4444-555555555555'}
    with mock.patch.object(sso, 'fetch_claims', return_value=claims):
        r = client.get('/student/sso/callback', query_string={'state': state, 'code': 'abc'})
    assert r.headers['Location'].endswith('/student/login')
    with client.session_transaction() as s:
        assert 'uid' not in s


def test_the_callback_without_a_started_sign_in_is_refused(client, ms_env):
    r = client.get('/student/sso/callback', query_string={'state': 'x', 'code': 'abc'})
    assert r.headers['Location'].endswith('/student/login')


def test_changed_or_missing_email_does_not_select_another_student(app, client, ms_env):
    email = f'{ROLL.lower()}@{DOMAIN}'
    with app.app_context():
        uid = db.query('SELECT id FROM users WHERE username=?', (ROLL,), one=True)['id']
    for changed in (None, 'different@' + DOMAIN):
        browser = app.test_client()
        q = _start(browser)
        claims = microsoft_claims(email, q['nonce'][0], MID, TENANT)
        claims['email'] = changed
        claims['preferred_username'] = 'unrelated@' + DOMAIN
        with mock.patch.object(sso, 'fetch_claims', return_value=claims):
            browser.get('/student/sso/callback', query_string={'state': q['state'][0], 'code': 'test'})
        with browser.session_transaction() as sess:
            assert sess['uid'] == uid


# ------------------------------------------------------- authenticator setup after sign-in
def _sign_in(client):
    state = _start(client)['state'][0]
    r = _callback(client, f'{ROLL.lower()}@{DOMAIN}', state)
    assert r.status_code == 302
    return r


@pytest.fixture()
def no_authenticator(app, ms_env):
    with app.app_context():
        uid = db.query("SELECT id FROM users WHERE username=?", (ROLL,), one=True)['id']
        for table in ('student_backup_codes', 'student_authenticators'):
            db.execute(f"DELETE FROM {table} WHERE user_id=?", (uid,))
    yield uid


def test_setup_page_has_no_password_or_email_code_step(client, no_authenticator):
    _sign_in(client)
    html = client.get('/setup/authenticator').get_data(as_text=True)
    assert 'Current password' not in html
    assert 'Email me a code' not in html
    assert 'Setup key' in html and 'Finish setup' in html


def test_a_student_can_finish_authenticator_setup_with_only_the_microsoft_sign_in(
        app, client, no_authenticator):
    import pyotp
    from feedback_system import authenticator as auth
    _sign_in(client)
    client.get('/setup/authenticator')
    with app.app_context():
        secret = auth.pending_secret(no_authenticator)
    code = pyotp.TOTP(secret, interval=auth.TOTP_STEP_SECONDS).now()
    with client.session_transaction() as s:
        tok = s['token']
    r = client.post('/setup/authenticator/confirm', data={'code': code, '_csrf': tok})
    assert r.status_code == 200
    with app.app_context():
        assert auth.is_active(no_authenticator)


def test_an_expired_proof_asks_for_microsoft_again_never_a_password(client, no_authenticator):
    _sign_in(client)
    with client.session_transaction() as s:
        s['auth_pw_until'] = 0
        s['auth_setup_until'] = 0
    r = client.get('/setup/authenticator')
    assert r.status_code == 302
    assert '/student/sso/start' in r.headers['Location'] and 'reauth=1' in r.headers['Location']


def test_reauth_start_works_while_already_signed_in(client, ms_env):
    _sign_in(client)
    r = client.get('/student/sso/start', query_string={'reauth': 1,
                                                       'next': '/setup/authenticator'})
    assert r.status_code == 302 and 'login.microsoftonline.com' in r.headers['Location']
    state = parse_qs(urlparse(r.headers['Location']).query)['state'][0]
    r = _callback(client, f'{ROLL.lower()}@{DOMAIN}', state)
    assert r.headers['Location'].endswith('/setup/authenticator')


# ------------------------------------- with the first-login gate ON (as in production)
@pytest.fixture()
def gate_on(app, no_authenticator):
    app.config['REQUIRE_ACCOUNT_SETUP'] = True
    yield
    app.config['REQUIRE_ACCOUNT_SETUP'] = False


def test_first_login_goes_straight_to_the_authenticator_qr_page(client, gate_on):
    _sign_in(client)
    r = client.get('/student/')
    assert r.status_code == 302 and r.headers['Location'].endswith('/setup/authenticator')
    html = client.get('/setup/authenticator').get_data(as_text=True)
    assert 'Setup key' in html and 'Current password' not in html


def test_an_old_session_without_proof_signs_in_again_instead_of_looping(client, gate_on):
    _sign_in(client)
    with client.session_transaction() as s:
        s.pop('auth_pw_until', None)
        s.pop('auth_setup_until', None)
    r = client.get('/setup/authenticator')
    assert '/student/sso/start' in r.headers['Location']
    r = client.get(r.headers['Location'])               # must NOT bounce back to the setup page
    assert 'login.microsoftonline.com' in r.headers['Location']
    state = parse_qs(urlparse(r.headers['Location']).query)['state'][0]
    r = _callback(client, f'{ROLL.lower()}@{DOMAIN}', state)    # while still logged in
    assert r.headers['Location'].endswith('/setup/authenticator')
    assert 'Setup key' in client.get('/setup/authenticator').get_data(as_text=True)


@pytest.mark.parametrize('assignment', ['microsoft_identity=NULL', 'microsoft_provisioned_roll=NULL'])
def test_email_alone_cannot_establish_a_binding(app, client, ms_env, assignment):
    with app.app_context():
        db.execute(f'UPDATE users SET {assignment} WHERE username=?', (ROLL,))
    page = _callback(client, f'{ROLL}@{DOMAIN}', _start(client)['state'][0])
    assert page.location.endswith('/student/login')
    with client.session_transaction() as sess:
        assert 'uid' not in sess and 'ms_link' not in sess


def _first_callback(browser, email, **changes):
    q = _start(browser)
    claims = microsoft_claims(email, q['nonce'][0], MID, TENANT)
    claims.update(preferred_username=email)
    claims.update(changes)
    with mock.patch.object(sso, 'fetch_claims', return_value=claims):
        return browser.get('/student/sso/callback',
                           query_string={'state': q['state'][0], 'code': 'synthetic'})


@pytest.mark.parametrize('legacy', [False, True])
def test_direct_first_login_and_return_without_graph_or_mail(app, client, ms_env, legacy):
    from feedback_system import mailer
    email = f'{ROLL}@{DOMAIN}'
    identity = sso.student_identity(microsoft_claims(email, '', MID, TENANT))
    with app.app_context():
        db.execute('UPDATE users SET microsoft_identity=?, microsoft_provisioned_roll=NULL, '
                   'email=NULL, email_verified=0 WHERE username=?', (identity if legacy else None, ROLL))
    with mock.patch.object(mailer, 'send_email') as send:
        response = _first_callback(client, email)
        assert response.location.endswith('/student/')
        assert client.get('/student/').status_code == 200
        with app.app_context():
            row = db.query('SELECT * FROM users WHERE username=?', (ROLL,), one=True)
            assert row['microsoft_identity'] == identity
            assert row['microsoft_provisioned_roll'] == ROLL
            assert row['email'] == email.lower()
        other = app.test_client()
        assert _first_callback(other, email, preferred_username='new@' + DOMAIN).location.endswith('/student/')
        assert _first_callback(app.test_client(), email, oid=TENANT).location.endswith('/student/login')
        send.assert_not_called()


@pytest.mark.parametrize('changes', [
    {'acct': 1}, {'idp': 'live.com'}, {'preferred_username': None},
    {'preferred_username': ROLL + '@example.invalid'}, {'upn': 'unknown@' + DOMAIN},
])
def test_unsafe_first_link_denied(app, client, ms_env, changes):
    with app.app_context():
        db.execute('UPDATE users SET microsoft_identity=NULL, microsoft_provisioned_roll=NULL '
                   'WHERE username=?', (ROLL,))
    assert _first_callback(client, f'{ROLL}@{DOMAIN}', **changes).location.endswith('/student/login')
    with app.app_context():
        assert db.query('SELECT microsoft_identity FROM users WHERE username=?',
                        (ROLL,), one=True)[0] is None


def test_different_object_with_same_email_refused(app, client, ms_env):
    with app.app_context():
        db.execute('UPDATE users SET microsoft_identity=? WHERE username=?', (TENANT + '/' + TENANT, ROLL))
    email = f'{ROLL.lower()}@{DOMAIN}'
    assert _callback(client, email, _start(client)['state'][0]).location.endswith('/student/login')
    with client.session_transaction() as sess:
        assert 'uid' not in sess


def test_shared_address_does_not_share_microsoft_lockout(app, client, ms_env, monkeypatch):
    monkeypatch.setitem(app.config, 'LOGIN_MAX_ATTEMPTS', 1)
    _callback(client, 'unlisted@' + DOMAIN, _start(client)['state'][0])
    email = f'{ROLL.lower()}@{DOMAIN}'
    assert _callback(client, email, _start(client)['state'][0]).location.endswith('/student/login')
    peer = app.test_client()
    # The failed provider identity stays locked even when it changes browsers.
    result = _callback(peer, 'unlisted@' + DOMAIN, _start(peer)['state'][0])
    assert b'Too many failed attempts' in peer.get(result.location).data
    assert _callback(peer, email, _start(peer)['state'][0]).location.endswith('/student/')


def test_logout_requires_csrf_and_revokes_one_session(app, client, ms_env):
    _sign_in(client)
    other = app.test_client()
    _sign_in(other)
    name = app.config['SESSION_COOKIE_NAME']
    saved = client.get_cookie(name).value
    restart = client.get('/student/sso/start', query_string={'reauth': '1'})
    state = parse_qs(urlparse(restart.location).query)['state'][0]
    assert _callback(client, f'{ROLL}@{DOMAIN}', state).location.endswith('/student/')
    stale = app.test_client()
    stale.set_cookie(name, saved)
    assert '/student/login' in stale.get('/student/').location
    saved = client.get_cookie(name).value
    page = client.get('/student/').get_data(as_text=True)
    assert '<form class="logout-form" method="post" action="/logout">' in page
    logout_form = page.split('<form class="logout-form"', 1)[1].split('</form>', 1)[0]
    assert 'type="submit"' in logout_form and 'Logout</button>' in logout_form
    token = token_from(client, '/student/')
    assert client.get('/logout').status_code == 405
    assert client.post('/logout').status_code == 400
    assert client.get('/student/').status_code == 200
    assert client.post('/logout', data={'_csrf': token}).status_code == 302
    client.set_cookie(name, saved)
    assert '/student/login' in client.get('/student/').location
    assert other.get('/student/').status_code == 200


def test_non_ascii_state_fails_cleanly(client, ms_env):
    _start(client)
    assert _callback(client, f'{ROLL}@{DOMAIN}', 'é').location.endswith('/student/login')


@pytest.mark.parametrize('changes', [
    {'exp': 1}, {'iat': 9999999999}, {'nbf': 9999999999}, {'iss': 'invalid'},
    {'azp': 'different-client'}, {'sub': None}, {'aud': [MID, 'second']},
    {'tid': []}, {'nonce': []}, {'email': {'invalid': True}},
])
def test_microsoft_refuses_invalid_claims(ms_env, changes):
    claims = microsoft_claims(f'{ROLL}@{DOMAIN}', 'nonce', MID, TENANT)
    with pytest.raises(sso.SSOError):
        sso.verified_email(sso.MICROSOFT, {**claims, **changes}, 'nonce', MID)


def test_signed_microsoft_token_and_key_rotation(ms_env, monkeypatch):
    import base64
    import io
    import json
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import rsa, padding

    def encode(raw):
        return base64.urlsafe_b64encode(raw).decode().rstrip('=')

    def integer(value):
        return encode(value.to_bytes((value.bit_length() + 7) // 8, 'big'))

    keys = {}
    fetched = []
    clock = [1000]
    monkeypatch.setattr(sso, '_KEY_CACHE', {})
    monkeypatch.setattr(sso.time, 'monotonic', lambda: clock[0])

    def jwks(url, timeout):
        assert url == f'https://login.microsoftonline.com/{TENANT}/discovery/v2.0/keys'
        fetched.append(url)
        return io.BytesIO(json.dumps({'keys': list(keys.values())}).encode())

    monkeypatch.setattr(sso.urllib.request, 'urlopen', jwks)
    for kid in ('first', 'second'):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        numbers = key.public_key().public_numbers()
        keys[kid] = {'kty': 'RSA', 'kid': kid, 'e': integer(numbers.e), 'n': integer(numbers.n)}
        head = encode(json.dumps({'alg': 'RS256', 'kid': kid}).encode())
        payload = encode(json.dumps({'tid': TENANT}).encode())
        body = head + '.' + payload
        sig = key.sign(body.encode(), padding.PKCS1v15(), hashes.SHA256())
        assert sso._decode_jwt_payload(body + '.' + encode(sig), sso.MICROSOFT)['tid'] == TENANT
        with pytest.raises(sso.SSOError):
            sso._decode_jwt_payload(body + '.' + encode(bytes(len(sig))), sso.MICROSOFT)
        clock[0] += 61
    assert len(fetched) == 2

def test_mocked_code_exchange_opens_only_bound_student_session(client, ms_env, monkeypatch):
    import base64
    import io
    import json
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import rsa, padding

    def encode(raw):
        return base64.urlsafe_b64encode(raw).decode().rstrip('=')

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    numbers = key.public_key().public_numbers()
    q = _start(client)
    claims = microsoft_claims(f'{ROLL}@{DOMAIN}', q['nonce'][0], MID, TENANT)
    head = encode(b'{"alg":"RS256","kid":"synthetic"}')
    body = head + '.' + encode(json.dumps(claims).encode())
    jwt = body + '.' + encode(key.sign(body.encode(), padding.PKCS1v15(), hashes.SHA256()))
    calls = []

    def provider(req, timeout):
        if isinstance(req, str):
            assert req == f'https://login.microsoftonline.com/{TENANT}/discovery/v2.0/keys'
            result = {'keys': [{'kid': 'synthetic', 'kty': 'RSA', 'n': encode(numbers.n.to_bytes(256, 'big')),
                                'e': encode(numbers.e.to_bytes(3, 'big'))}]}
            calls.append('keys')
        else:
            assert req.full_url == f'https://login.microsoftonline.com/{TENANT}/oauth2/v2.0/token'
            form = parse_qs(req.data.decode())
            assert form['code'] == ['test-code'] and form['grant_type'] == ['authorization_code']
            assert form['redirect_uri'] == q['redirect_uri']
            result = {'id_token': jwt}
            calls.append('token')
        return io.BytesIO(json.dumps(result).encode())

    monkeypatch.setattr(sso, '_KEY_CACHE', {})
    monkeypatch.setattr(sso.urllib.request, 'urlopen', provider)
    response = client.get('/student/sso/callback', query_string={'state': q['state'][0], 'code': 'test-code'})
    assert response.location.endswith('/student/')
    assert calls == ['token', 'keys']
    assert client.get('/student/').status_code == 200


@pytest.mark.parametrize('response', [b'[]', b'{"id_token":{}}', b'{"id_token":"bad"}', b'invalid json'])
def test_malformed_exchange_response_returns_to_login(client, ms_env, monkeypatch, response):
    import io
    monkeypatch.setattr(sso.urllib.request, 'urlopen', lambda *a, **kw: io.BytesIO(response))
    state = _start(client)['state'][0]
    result = client.get('/student/sso/callback', query_string={'state': state, 'code': 'test-code'})
    assert result.status_code == 302 and result.location.endswith('/student/login')
    with client.session_transaction() as sess:
        assert 'uid' not in sess

@pytest.mark.parametrize('same_object', [False, True])
def test_student_recovery_checks_linked_microsoft_identity(app, client, no_authenticator, same_object):
    import pyotp
    from feedback_system import authenticator
    from helpers import logout
    email = f'{ROLL.lower()}@{DOMAIN}'
    _sign_in(client)
    with client.session_transaction() as sess:
        uid = sess['uid']
    with app.app_context():
        seed = authenticator.begin_enrollment(uid)
        assert authenticator.confirm_enrollment(uid, pyotp.TOTP(seed).now())
    logout(client)
    prefix = '/lost-phone/sso/microsoft'
    start = client.post(prefix + '/start', data={'role': 'student', 'ident': ROLL,
                                                 '_csrf': token_from(client, '/student/login')})
    q = parse_qs(urlparse(start.location).query)
    claims = microsoft_claims(email, q['nonce'][0], MID, TENANT)
    if not same_object:
        claims['oid'] = TENANT
    with mock.patch.object(sso, 'fetch_claims', return_value=claims):
        client.get(prefix + '/callback', query_string={'code': 'test', 'state': q['state'][0]})
    with client.session_transaction() as sess:
        assert (sess.get('recov_proof', {}).get('uid') == uid) == same_object
