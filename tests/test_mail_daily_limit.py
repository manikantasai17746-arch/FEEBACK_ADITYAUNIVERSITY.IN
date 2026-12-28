"""One shared daily e-mail quota (450) for every role; it resets at 9 AM India time."""
from datetime import datetime, timedelta, timezone


from feedback_system import mailer

IST = timezone(timedelta(hours=5, minutes=30))


def test_window_resets_at_9am_india_time():
    before_nine = datetime(2026, 12, 28, 8, 59, tzinfo=IST)
    at_nine = datetime(2026, 12, 28, 9, 0, tzinfo=IST)
    assert mailer.mail_day_key(before_nine) == '2026-12-27'
    assert mailer.mail_day_key(at_nine) == '2026-12-28'


def test_limit_stops_sending_and_counts_only_accepted_mails(app, monkeypatch):
    sent = []

    class FakeConnection:
        def send(self, msg, user, password):
            sent.append(msg['To'])

        def close(self):
            pass

    monkeypatch.setenv('MAIL_USER', 'portal@example.org')
    monkeypatch.setenv('MAIL_APP_PASSWORD', 'fake')
    monkeypatch.setattr(mailer, '_MailConnection', FakeConnection)
    monkeypatch.setattr(mailer, 'MAIL_DAILY_LIMIT', 2)
    monkeypatch.setattr(mailer, 'mail_day_key', lambda now=None: '1999-01-01')
    with app.app_context():
        results = [mailer.send_email(f'user{i}@example.org', 'Hi', 'Body') for i in range(3)]
        assert results == [True, True, False]
        assert 'daily e-mail limit' in mailer.last_failure()
        assert mailer.mail_sent_today() == 2
    assert len(sent) == 2


def test_failed_send_does_not_use_up_the_quota(app, monkeypatch):
    class BrokenConnection:
        def send(self, msg, user, password):
            raise RuntimeError('relay refused')

        def close(self):
            pass

    monkeypatch.setenv('MAIL_USER', 'portal@example.org')
    monkeypatch.setenv('MAIL_APP_PASSWORD', 'fake')
    monkeypatch.setattr(mailer, '_MailConnection', BrokenConnection)
    monkeypatch.setattr(mailer, 'mail_day_key', lambda now=None: '1999-01-02')
    with app.app_context():
        assert mailer.send_email('user@example.org', 'Hi', 'Body') is False
        assert mailer.mail_sent_today() == 0


def test_new_window_starts_from_zero(app, monkeypatch):
    class OkConnection:
        def send(self, msg, user, password):
            pass

        def close(self):
            pass

    monkeypatch.setenv('MAIL_USER', 'portal@example.org')
    monkeypatch.setenv('MAIL_APP_PASSWORD', 'fake')
    monkeypatch.setattr(mailer, '_MailConnection', OkConnection)
    monkeypatch.setattr(mailer, 'MAIL_DAILY_LIMIT', 1)
    day = {'key': '1999-01-03'}
    monkeypatch.setattr(mailer, 'mail_day_key', lambda now=None: day['key'])
    with app.app_context():
        assert mailer.send_email('a@example.org', 'Hi', 'Body') is True
        assert mailer.send_email('b@example.org', 'Hi', 'Body') is False
        day['key'] = '1999-01-04'          # 9 AM next day: a new window
        assert mailer.send_email('b@example.org', 'Hi', 'Body') is True
        assert mailer.mail_sent_today() == 1
