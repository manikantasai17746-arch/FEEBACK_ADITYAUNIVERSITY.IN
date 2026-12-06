"""The legacy Microsoft POST accepts a login hint without identifying the student."""
from urllib.parse import parse_qs, urlparse

import pytest

from helpers import token_from

TENANT = '11111111-2222-3333-4444-555555555555'
DOMAIN = 'adityauniversity.in'


@pytest.fixture()
def ms_env(monkeypatch):
    monkeypatch.setenv('MICROSOFT_CLIENT_ID', 'microsoft-client-id')
    monkeypatch.setenv('MICROSOFT_CLIENT_SECRET', 'm-secret')
    monkeypatch.setenv('MICROSOFT_TENANT_ID', TENANT)


def test_modal_uses_direct_microsoft_sign_in(client, ms_env):
    html = client.get('/student/login').get_data(as_text=True)
    assert 'id="lpStudentMicrosoft"' in html and 'id="lpMailForm"' not in html


@pytest.mark.parametrize('email', ['26b21cs073@' + DOMAIN, 'someone@gmail.com'])
def test_old_mail_form_returns_to_microsoft_only_login(client, ms_env, email):
    response = client.post('/student/login', data={'student_email': email,
                           '_csrf': token_from(client, '/student/login')}, follow_redirects=True)
    assert b'Continue with Microsoft' in response.data
    assert b'Email me a 6-digit code' not in response.data
    with client.session_transaction() as session:
        assert 'uid' not in session


def test_college_mail_goes_to_microsoft_with_login_hint(client, ms_env):
    email = f'26b21cs073@{DOMAIN}'
    r = client.post('/student/login/microsoft', data={'student_email': email,
                                                      '_csrf': token_from(client, '/student/login')})
    assert r.status_code == 302
    q = parse_qs(urlparse(r.headers['Location']).query)
    assert r.headers['Location'].startswith('https://login.microsoftonline.com/')
    assert q['login_hint'] == [email]
