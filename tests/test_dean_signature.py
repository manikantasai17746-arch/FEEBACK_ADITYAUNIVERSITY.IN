"""Check the final MIME message without a network connection."""
from flask import Flask, g

from feedback_system import dean_signature, mailer


def test_contact_card_and_private_mail(monkeypatch):
    messages = []
    monkeypatch.setenv('MAIL_USER', 'sender@example.test')
    monkeypatch.setenv('MAIL_APP_PASSWORD', 'unused')
    monkeypatch.setattr(mailer._MailConnection, 'send',
                        lambda self, msg, *args: messages.append(msg))
    with Flask(__name__).test_request_context():
        g.user = dict(role='dean', name='A & B', designation='Associate Dean, CSE',
                      email='dean@example.test')
        notice = mailer.notice_html('Notice', 'Message')
        assert mailer.send_dean_email('hod@example.test', 'Notice', 'Message', notice)
        assert mailer.send_email('student@example.test', 'Login code', 'Example')
        g.user = dict(role='admin')
        assert mailer.send_dean_email('hod@example.test', 'Notice', 'Message', notice)
    signed, otp, admin = messages
    html = signed.get_body(('html',)).get_content()
    assert 'A &amp; B' in html and 'Associate Dean, CSE' in html
    assert 'https://tlfeedback.adityauniversity.in' in html
    assert 'dean@example.test' in signed.get_body(('plain',)).get_content()
    assert html.count('cid:dean-contact') == 1
    images = [p for p in signed.walk() if p['Content-ID'] == '<dean-contact>']
    assert len(images) == 1 and images[0].get_payload(decode=True).startswith(b'\x89PNG')
    for msg in (otp, admin):
        assert 'dean-contact' not in msg.get_body(('html',)).get_content()
        assert not any(p['Content-ID'] == '<dean-contact>' for p in msg.walk())


def test_vcard_uses_profile_and_escapes_fields():
    fields = dean_signature.contact(dict(name='A; B\nC', designation='Dean, CSE', email=''))
    card = dean_signature.vcard(*fields)
    assert 'FN:A\\; B C\r\n' in card and 'TITLE:Dean\\, CSE\r\n' in card
    assert 'EMAIL' not in card and 'TEL:' not in card
    assert 'ORG:Aditya University\r\n' in card and 'URL:https://tlfeedback.adityauniversity.in' in card
