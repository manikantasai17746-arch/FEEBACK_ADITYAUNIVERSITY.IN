"""STUDENT_MAILS=off stops every e-mail to students (notices, reminders, login/verification codes)."""
import pytest

from feedback_system import mailer


@pytest.mark.parametrize('value,expected', [
    ('on', True), ('1', True), ('TRUE', True), ('yes', True),
    ('off', False), ('0', False), ('no', False), ('whatever', False)])
def test_switch_values(app, monkeypatch, value, expected):
    monkeypatch.setenv('STUDENT_MAILS', value)
    with app.app_context():
        assert mailer.student_mails_enabled() is expected


def test_default_is_on_in_tests_and_off_otherwise(app, monkeypatch):
    monkeypatch.delenv('STUDENT_MAILS', raising=False)
    with app.app_context():
        assert mailer.student_mails_enabled() is True
        app.testing = False
        try:
            assert mailer.student_mails_enabled() is False
        finally:
            app.testing = True


def test_everything_to_students_stops_when_off(app, client, monkeypatch):
    monkeypatch.setenv('STUDENT_MAILS', 'off')
    sent = []
    monkeypatch.setattr(mailer, 'send_email', lambda to, *a, **k: sent.append(to) or True)
    from feedback_system import form_open_mail, verification
    with app.test_request_context('/'):
        assert form_open_mail.notify_opened([1, 2]) == {}
        assert form_open_mail.process_queue() == {'status': 'disabled'}
        assert form_open_mail.release_batch('x') is False
        assert 'switched off' in verification.send_student_code(
            {'id': 1}, 'a@adityauniversity.in', verification.STUDENT_FEEDBACK)
    from helpers import get_csrf
    landing = client.get('/').get_data(as_text=True)
    page = client.post('/student/login/code', data={
        '_csrf': get_csrf(landing), 'student_email': 'a1@adityauniversity.in'},
        follow_redirects=True).get_data(as_text=True)
    assert 'unavailable' in page
    assert 'lpStudentAnotherWay' not in landing
    assert sent == []


def test_security_and_authenticator_notices_to_students_are_muted_when_off(app, monkeypatch):
    monkeypatch.setenv('STUDENT_MAILS', 'off')
    with app.app_context():
        assert mailer.mute_for('student') is True
        assert mailer.mute_for('hod') is False and mailer.mute_for('dean') is False
    monkeypatch.setenv('STUDENT_MAILS', 'on')
    with app.app_context():
        assert mailer.mute_for('student') is False


def test_first_login_and_authenticator_setup_codes_to_students_are_off(app, monkeypatch):
    from feedback_system import auth, db
    monkeypatch.setenv('STUDENT_MAILS', 'off')
    sent = []
    monkeypatch.setattr(mailer, 'send_email', lambda to, *a, **k: sent.append(to) or True)
    with app.app_context():
        db.execute("INSERT INTO users(username,name,role,is_active,password_hash) "
                   "VALUES('s9','S','student',1,'x')")
        sid = db.query("SELECT id FROM users WHERE username='s9'", one=True)['id']
        for purpose in ('verify_email', auth.AUTH_SETUP_PURPOSE):
            ok, msg = auth._send_code(sid, purpose, 's9@adityauniversity.in')
            assert not ok and 'switched off' in msg
    assert sent == []
