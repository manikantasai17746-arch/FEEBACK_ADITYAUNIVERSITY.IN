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
