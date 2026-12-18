"""The "Copy code" button in code e-mails and the public /copy-code page it opens."""
import re

from feedback_system import mailer

BASE = 'https://feedback.example.edu'


def test_code_email_has_a_copy_button_when_the_base_url_is_set(monkeypatch):
    monkeypatch.setenv('APP_BASE_URL', BASE + '/')
    _, text, html = mailer.code_email('482913', 'student_feedback', 10)
    assert f'href="{BASE}/copy-code#c=482913"' in html and '>Copy code<' in html
    assert 'Tap Copy code' in html
    assert 'copy-code' not in text                      # the plain-text part is unchanged


def test_deletion_code_emails_get_a_red_copy_button(monkeypatch):
    monkeypatch.setenv('APP_BASE_URL', BASE)
    _, _, html = mailer.delete_code_email('731502', 'hod', '1234', 'Dr. Sample', 'a@x.test', 10)
    assert f'{BASE}/copy-code#c=731502' in html and 'background:#B3261E' in html


def test_no_button_without_a_configured_base_url_or_for_odd_codes(monkeypatch):
    monkeypatch.delenv('APP_BASE_URL', raising=False)
    _, _, html = mailer.code_email('482913', 'student_login', 10)
    assert 'copy-code' not in html and 'select it, then copy' in html
    monkeypatch.setenv('APP_BASE_URL', BASE)
    assert mailer.copy_code_button('12<script>') == ''
    assert mailer.copy_code_button('') == '' and mailer.copy_code_button('123') == ''
    monkeypatch.setenv('APP_BASE_URL', 'javascript:alert(1)//')
    assert mailer.copy_code_button('482913') == ''


def test_the_link_never_comes_from_the_request_host(app, monkeypatch):
    monkeypatch.delenv('APP_BASE_URL', raising=False)
    with app.test_request_context('/', headers={'Host': 'evil.example'}):
        _, _, html = mailer.code_email('482913', 'student_login', 10)
    assert 'evil.example' not in html and 'copy-code' not in html


def test_copy_page_is_public_static_and_private(client):
    r = client.get('/copy-code')
    assert r.status_code == 200
    body = r.get_data(as_text=True)
    assert 'js/copy_code.js' in body and 'noindex' in body
    assert r.headers['Referrer-Policy'] == 'no-referrer'
    assert 'no-store' in r.headers['Cache-Control']
    assert not re.search(r'\b\d{6}\b', body)            # a code is never rendered by the server
    r2 = client.get('/copy-code?c=482913')               # a code in the query string is ignored
    assert '482913' not in r2.get_data(as_text=True)
