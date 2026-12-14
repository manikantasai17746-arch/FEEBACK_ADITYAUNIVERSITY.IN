from email.message import EmailMessage

from feedback_system import mailer


def test_send_email_embeds_inline_images_in_html_alternative(monkeypatch):
    sent = []

    class FakeSMTP:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def login(self, *args):
            pass

        def send_message(self, message):
            sent.append(message)

    monkeypatch.setenv('MAIL_USER', 'sender@example.com')
    monkeypatch.setenv('MAIL_APP_PASSWORD', 'app-password')
    monkeypatch.setenv('SMTP_PORT', '465')
    monkeypatch.setattr(mailer.smtplib, 'SMTP_SSL', FakeSMTP)

    assert mailer.send_email(
        'hod@example.com', 'Results published', 'Read the results',
        '<img src="cid:dean-signature"><img src="cid:university-qr">'
        '<img src="cid:accreditation-strip">',
        inline_images=[
            ('dean-signature', b'fake-png-bytes', 'image/png'),
            ('university-qr', b'fake-qr-bytes', 'image/png'),
            ('accreditation-strip', b'fake-accreditation-bytes', 'image/png'),
        ])

    message = sent[0]
    assert isinstance(message, EmailMessage)
    html_part = message.get_body(preferencelist=('html',))
    assert '<img src="cid:dean-signature">' in html_part.get_content()
    assert '<img src="cid:university-qr">' in html_part.get_content()
    assert '<img src="cid:accreditation-strip">' in html_part.get_content()
    images = [part for part in message.walk() if part.get_content_type() == 'image/png']
    assert {image['Content-ID'] for image in images} == {
        '<dean-signature>', '<university-qr>', '<accreditation-strip>'}
    assert {image.get_content() for image in images} == {
        b'fake-png-bytes', b'fake-qr-bytes', b'fake-accreditation-bytes'}


def test_import_rejection_is_private_and_next_account_still_sent(monkeypatch, caplog):
    from unittest.mock import MagicMock
    relay = MagicMock()
    monkeypatch.setenv('MAIL_USER', 'portal@example.org')
    monkeypatch.setenv('MAIL_APP_PASSWORD', 'fake')
    monkeypatch.setenv('SMTP_PORT', '587')
    monkeypatch.setattr(mailer.smtplib, 'SMTP', relay)
    smtp = relay.return_value.__enter__.return_value
    smtp.send_message.side_effect = [
        mailer.smtplib.SMTPRecipientsRefused({'one@outlook.com': (550, b'private reason')}), {}]
    with mailer.import_sender() as send:
        assert not send('one@outlook.com', 'First', 'secret password')
        assert send('two@outlook.com', 'Next', 'new password')
    assert relay.call_count == smtp.starttls.call_count == smtp.login.call_count == 2
    assert 'code=550' in caplog.text
    assert all(x not in caplog.text for x in ('one@outlook.com', 'private reason', 'password'))
