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
    # Every e-mail is shown in the themed card, which adds the sun picture.
    assert {image['Content-ID'] for image in images} == {
        '<dean-signature>', '<university-qr>', '<accreditation-strip>', '<feedback-sun>'}
    contents = {image['Content-ID']: image.get_content() for image in images}
    assert contents['<dean-signature>'] == b'fake-png-bytes'
    assert contents['<university-qr>'] == b'fake-qr-bytes'
    assert contents['<accreditation-strip>'] == b'fake-accreditation-bytes'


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


def test_every_email_is_wrapped_in_the_theme_card(monkeypatch):
    """Plain-text, old-style HTML and themed HTML all leave as the same card."""
    sent = []

    class FakeSMTP:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def login(self, *a): pass
        def send_message(self, message): sent.append(message)

    monkeypatch.setenv('MAIL_USER', 'sender@example.com')
    monkeypatch.setenv('MAIL_APP_PASSWORD', 'app-password')
    monkeypatch.setenv('SMTP_PORT', '465')
    monkeypatch.setattr(mailer.smtplib, 'SMTP_SSL', FakeSMTP)

    assert mailer.send_email('a@example.com', 'Plain text only', 'Hello,\n\nA new email.')
    assert mailer.send_email('b@example.com', 'Old style', '<h2>Old title</h2><p>Body</p>')
    subject, text, html = mailer.code_email('123456', 'student_login', 10)
    assert mailer.send_email('c@example.com', subject, text, html)
    for message in sent:
        body = message.get_body(preferencelist=('html',)).get_content()
        assert body.count('<!--fb-card-->') == 1
        assert '>TL FEEDBACK<' in body and 'cid:feedback-sun' in body
        assert any(p.get_content_type() == 'image/png' and p['Content-ID'] == '<feedback-sun>'
                   for p in message.walk())
    assert 'Old title' in sent[1].get_body(preferencelist=('html',)).get_content()


def test_codes_and_passwords_select_in_one_tap_but_other_boxes_do_not():
    _, _, code_html = mailer.code_email('482913', 'student_login', 10)
    _, _, cred_html = mailer.credentials_email('hod', '1234', 'Dr. Sample', 'Temp#8841', 'https://x.test')
    _, _, del_html = mailer.delete_code_email('731502', 'hod', '1234', 'Dr. Sample', 'a@x.test', 10)
    assert code_html.count('-webkit-user-select:all') == 1 and 'then choose Copy' in code_html
    assert cred_html.count('-webkit-user-select:all') == 2 and 'then choose Copy' in cred_html
    assert del_html.count('-webkit-user-select:all') == 1
    plain = mailer.card('Other', mailer.details_box([('Title', 'Improve labs'), ('Priority', 'High')]))
    assert 'user-select' not in plain and '&#x29C9;' not in plain
    for html in (code_html, cred_html, del_html):
        assert '&#x29C9;' not in html
        assert '<script' not in html and 'onclick=' not in html
    for value in ('1234', 'Temp#8841'):
        assert f'>{value}</span>' in cred_html
    assert '>482913</span>' in code_html
    assert '&lt;&amp;&gt;</span>' in mailer.details_box([('ID', '<&>')], copy=True)


def test_failed_send_reports_a_safe_reason_and_retries_a_dropped_connection(monkeypatch):
    import smtplib
    monkeypatch.setenv('MAIL_USER', 'sender@example.com')
    monkeypatch.setenv('MAIL_APP_PASSWORD', 'pw')
    attempts = []

    def run(error):
        attempts.clear()

        class Conn:
            def send(self, *a):
                attempts.append(1)
                raise error

            def close(self):
                pass
        monkeypatch.setattr(mailer, '_MailConnection', Conn)
        return mailer.send_email('hod@example.com', 'Hi', 'Body')

    assert run(smtplib.SMTPAuthenticationError(535, b'bad')) is False
    assert 'login' in mailer.last_failure() and len(attempts) == 1
    assert run(smtplib.SMTPDataError(550, b'Daily user sending quota exceeded')) is False
    assert 'sending limit' in mailer.last_failure() and len(attempts) == 1
    assert run(smtplib.SMTPServerDisconnected('gone')) is False
    assert 'could not be reached' in mailer.last_failure() and len(attempts) == 2   # one retry
    assert mailer.send_email('not-an-address', 'Hi', 'Body') is False
    assert 'not valid' in mailer.last_failure()
