"""Regression: "Continue with Microsoft" on the student login (Bug A).

``/student/login/microsoft`` called a helper, ``_begin_student_sso``, that an earlier
refactor deleted, so the button answered HTTP 500.  These tests pin the restored
behaviour: the typed college mail goes to Microsoft as ``login_hint``, the state/nonce are
stored in the session, unsafe ``next`` targets are dropped, and a missing or unsafe
Microsoft configuration fails with a friendly redirect, never a 500.

The database defaults to a throwaway SQLite file.  Set ``FFS_TEST_DATABASE_URL`` to a
``postgresql://`` URL (an empty scratch database) to run the same tests on PostgreSQL.
"""
import os
import tempfile
from urllib.parse import parse_qs, urlparse

import pytest

from feedback_system import create_app

from helpers import token_from

TENANT = '11111111-2222-3333-4444-555555555555'
DOMAIN = 'adityauniversity.in'
EMAIL = f'26b21cs073@{DOMAIN}'
FAILED_MESSAGE = 'Microsoft sign-in is not available right now'


@pytest.fixture()
def app():
    tmp = tempfile.mkdtemp(prefix='ffs-ms-begin-')
    return create_app({
        'TESTING': True, 'DATABASE': os.path.join(tmp, 't.db'),
        'DATABASE_URL': os.environ.get('FFS_TEST_DATABASE_URL') or None,
        'SECRET_KEY': 'k', 'AUTO_IMPORT': False, 'LOGIN_MAX_ATTEMPTS': 500,
        'REQUIRE_ACCOUNT_SETUP': False,
        'TOTP_ENCRYPTION_KEY': 'slFqyvDkoDYXvVZAqiTyPsKcY1ekJ684A0nVc5i4JME=',
    })


@pytest.fixture()
def ms_env(monkeypatch):
    monkeypatch.setenv('MICROSOFT_CLIENT_ID', 'microsoft-client-id')
    monkeypatch.setenv('MICROSOFT_CLIENT_SECRET', 'm-secret')
    monkeypatch.setenv('MICROSOFT_TENANT_ID', TENANT)


@pytest.fixture()
def no_ms(monkeypatch):
    for name in ('MICROSOFT_CLIENT_ID', 'MICROSOFT_CLIENT_SECRET', 'MICROSOFT_TENANT_ID'):
        monkeypatch.delenv(name, raising=False)


def _post_button(client, email=EMAIL, **extra):
    data = {'student_email': email, '_csrf': token_from(client, '/student/login'), **extra}
    return client.post('/student/login/microsoft', data=data)


def _sso_session(client):
    with client.session_transaction() as s:
        return s.get('student_sso')


def _query(response):
    return parse_qs(urlparse(response.headers['Location']).query)


# --------------------------------------------------------------------------- the button
def test_button_redirects_to_college_tenant_with_login_hint(client, ms_env):
    r = _post_button(client)
    assert r.status_code == 302
    loc = urlparse(r.headers['Location'])
    assert loc.scheme == 'https' and loc.netloc == 'login.microsoftonline.com'
    assert loc.path == f'/{TENANT}/oauth2/v2.0/authorize'
    q = _query(r)
    assert q['login_hint'] == [EMAIL]
    assert q['client_id'] == ['microsoft-client-id']
    assert q['response_type'] == ['code']
    assert q['redirect_uri'][0].endswith('/student/sso/callback')


def test_button_stores_matching_state_and_nonce_in_session(client, ms_env):
    r = _post_button(client)
    q = _query(r)
    pending = _sso_session(client)
    assert pending and pending['state'] == q['state'][0] and pending['nonce'] == q['nonce'][0]
    assert len(pending['state']) >= 24 and len(pending['nonce']) >= 24
    assert pending['next'] is None


def test_each_click_gets_fresh_state_and_nonce(client, ms_env):
    first = _query(_post_button(client))
    second = _query(_post_button(client))
    assert first['state'] != second['state'] and first['nonce'] != second['nonce']


def test_button_keeps_a_safe_next_target(client, ms_env):
    _post_button(client, next='/student/dashboard')
    assert _sso_session(client)['next'] == '/student/dashboard'


@pytest.mark.parametrize('email', ['someone@gmail.com', 'not-an-email', f'@{DOMAIN}'])
def test_non_college_mail_never_reaches_microsoft(client, ms_env, email):
    r = _post_button(client, email=email)
    assert r.status_code == 200
    assert 'login.microsoftonline.com' not in (r.headers.get('Location') or '')
    assert _sso_session(client) is None


def test_empty_mail_never_reaches_microsoft(client, ms_env):
    r = _post_button(client, email='')
    assert r.status_code < 500
    assert 'login.microsoftonline.com' not in (r.headers.get('Location') or '')
    assert _sso_session(client) is None


# ---------------------------------------------------------- missing / unsafe configuration
def test_button_without_microsoft_configuration_redirects_with_message(client, no_ms):
    r = _post_button(client)
    assert r.status_code == 302
    assert urlparse(r.headers['Location']).path == '/student/login'
    assert _sso_session(client) is None
    page = client.get('/student/login').get_data(as_text=True)
    assert FAILED_MESSAGE in page


def test_button_with_non_guid_tenant_is_refused(client, monkeypatch):
    """A multi-tenant ('common') endpoint would trust any Azure tenant: must be refused."""
    monkeypatch.setenv('MICROSOFT_CLIENT_ID', 'microsoft-client-id')
    monkeypatch.setenv('MICROSOFT_CLIENT_SECRET', 'm-secret')
    monkeypatch.setenv('MICROSOFT_TENANT_ID', 'common')
    r = _post_button(client)
    assert r.status_code == 302
    assert urlparse(r.headers['Location']).path == '/student/login'
    assert _sso_session(client) is None


def test_direct_start_without_configuration_redirects_with_message(client, no_ms):
    r = client.get('/student/sso/start')
    assert r.status_code == 302
    assert urlparse(r.headers['Location']).path == '/student/login'
    assert _sso_session(client) is None
    assert FAILED_MESSAGE in client.get('/student/login').get_data(as_text=True)


# ------------------------------------------------------------------ unsafe redirect targets
UNSAFE = ['https://evil.example/x', 'http://evil.example', '//evil.example/x',
          '/\\evil.example', 'javascript:alert(1)', 'evil.example', '/ok\r\nSet-Cookie: x=1']


@pytest.mark.parametrize('target', UNSAFE)
def test_button_drops_unsafe_next(client, ms_env, target):
    r = _post_button(client, next=target)
    assert r.status_code == 302
    assert r.headers['Location'].startswith('https://login.microsoftonline.com/')
    assert _sso_session(client)['next'] is None


@pytest.mark.parametrize('target', UNSAFE)
def test_direct_start_drops_unsafe_next(client, ms_env, target):
    r = client.get('/student/sso/start', query_string={'next': target})
    assert r.status_code == 302
    assert _sso_session(client)['next'] is None


def test_direct_start_keeps_safe_next(client, ms_env):
    client.get('/student/sso/start', query_string={'next': '/student/dashboard'})
    assert _sso_session(client)['next'] == '/student/dashboard'


# ------------------------------------------------------------ existing flow is unchanged
def test_direct_start_sends_no_login_hint(client, ms_env):
    r = client.get('/student/sso/start')
    assert r.status_code == 302
    q = _query(r)
    assert 'login_hint' not in q and q['state'] == [_sso_session(client)['state']]


def test_button_requires_csrf(client, ms_env):
    r = client.post('/student/login/microsoft', data={'student_email': EMAIL})
    assert r.status_code in (400, 403)
    assert _sso_session(client) is None
