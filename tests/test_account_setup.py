"""Current password-recovery routing and supported account roles."""
import re

import pytest

from feedback_system import mailer
from helpers import get_csrf


@pytest.fixture()
def sent(monkeypatch):
    recipients = []
    monkeypatch.setattr(
        mailer, 'send_email',
        lambda to, subject, text, html=None: recipients.append(to) or True)
    return recipients


def _post(client, path, **data):
    token = get_csrf(client.get(path).get_data(as_text=True))
    return client.post(path, data={**data, '_csrf': token})


def test_forgot_password_offers_only_supported_roles(client):
    page = client.get('/forgot-password').get_data(as_text=True)
    role_options = re.findall(r'<option value="([^"]+)"', page)

    assert role_options == ['student', 'hod', 'dean']


@pytest.mark.parametrize('role', ['teacher', 'unknown'])
def test_generic_forgot_password_rejects_unsupported_roles(app, client, sent, role):
    response = _post(client, '/forgot-password', role=role, ident='6817')

    assert response.status_code == 200
    assert b'Please enter your ID.' in response.data
    assert sent == []
    with client.session_transaction() as session:
        assert 'reset_who' not in session


def test_admin_reset_uses_the_two_email_flow(app, client, sent):
    """Admin recovery is separate and requires the two registered addresses."""
    response = _post(
        client, '/forgot-password', role='admin', ident='admin@college.edu')

    assert response.status_code == 302
    assert response.headers['Location'].endswith('/admin/forgot-password')
    assert not sent


def test_login_pages_link_to_forgot_password(client):
    assert b'/forgot-password' in client.get('/admin/login').data
    teacher = client.get('/teacher/login')
    assert teacher.status_code == 302
    assert teacher.headers['Location'].endswith('/')
