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


def test_security_page_tells_students_to_use_the_old_authenticator_when_mails_are_off(
        app, monkeypatch):
    from flask import render_template
    page = {}
    for value in ('off', 'on'):
        monkeypatch.setenv('STUDENT_MAILS', value)
        for role in ('student', 'hod'):
            with app.test_request_context('/account/security'):
                page[value, role] = render_template(
                    'account_security.html', role=role, active=True, remaining=5, total=10,
                    locked=0)
    off = page['off', 'student']
    assert 'student-mails-off-note' in off and 'without any e-mail code' in off
    assert 'No mails are being sent right now.' in off and 'flash-error' in off
    # a student who lost the phone resets directly: no e-mail code is offered
    assert 'student-direct-reset' in off and 'Reset authenticator' in off
    assert 'Email me a recovery code' not in off
    # switch on, and staff pages, keep the e-mail recovery box and show no note
    assert 'Email me a recovery code' in page['on', 'student']
    assert 'student-mails-off-note' not in page['on', 'student']
    assert 'Email me a recovery code' in page['off', 'hod']
    assert 'student-mails-off-note' not in page['off', 'hod']


def test_admin_switch_overrides_the_env_variable(app, admin, monkeypatch):
    from helpers import get_csrf
    monkeypatch.setenv('STUDENT_MAILS', 'off')
    page = admin.get('/admin/student-emails').get_data(as_text=True)
    assert 'All student e-mails: OFF' in page
    for value, expected in (('1', True), ('0', False)):
        r = admin.post('/admin/student-mails', data={'_csrf': get_csrf(page), 'enabled': value},
                       follow_redirects=True)
        page = r.get_data(as_text=True)
        assert r.status_code == 200
        with app.app_context():
            assert mailer.student_mails_enabled() is expected
    assert admin.post('/admin/student-mails',
                      data={'_csrf': get_csrf(page), 'enabled': 'x'}).status_code == 400
    with app.app_context():
        from feedback_system import db
        db.execute('DELETE FROM mail_settings')   # the test database is shared


def test_admin_can_limit_student_mails_to_chosen_departments(app, admin, monkeypatch):
    from feedback_system import db
    from feedback_system.import_data import import_timetable
    from helpers import get_csrf
    monkeypatch.setenv('STUDENT_MAILS', 'on')
    data = ([('CSE', 'A', 'CS1', 'Programming', 'FA701', 'Faculty One', 'SX001'),
             ('ECE', 'A', 'EC1', 'Circuits', 'FA702', 'Faculty Two', 'SX002')],
            {'CSE': 'Computer Science', 'ECE': 'Electronics'})
    with app.app_context():
        import_timetable(app, 1, '2026-27', raw_data=data)
        ids = {r['code']: r['id'] for r in db.query('SELECT id, code FROM branches')}
        stu = {r['roll']: r['id'] for r in db.query("SELECT id, roll FROM users WHERE roll IN ('SX001','SX002')")}
        assert mailer.mail_branch_ids() is None           # nothing chosen = every department
        assert mailer.student_mail_ok(stu['SX001']) and mailer.student_mail_ok(stu['SX002'])
    assert 'id="mail-departments"' not in admin.get('/admin/').get_data(as_text=True)
    page = admin.get('/admin/student-emails').get_data(as_text=True)
    assert 'href="/admin/student-emails"' in page
    with app.app_context():
        counts = mailer.students_per_branch()
    for code in ('CSE', 'ECE'):
        assert f'<strong>{code}</strong>' in page
        assert counts[ids[code]] >= 1
    with app.app_context():
        terms = {(r['branch_id'], r['semester_id']) for r in db.query('SELECT DISTINCT branch_id, semester_id FROM timetables')}
    cse_pairs = [f"{b}:{s}" for b, s in terms if b == ids['CSE']]
    r = admin.post('/admin/student-mail-departments',
                   data={'_csrf': get_csrf(page), 'pair': cse_pairs + ['999999:1', 'x']},
                   follow_redirects=True)
    assert r.status_code == 200
    with app.app_context():
        assert mailer.mail_branch_ids() == {ids['CSE']}
        assert mailer.student_mail_ok(stu['SX001']) is True
        assert mailer.student_mail_ok(stu['SX002']) is False
        assert mailer.branch_mail_ok(ids['CSE']) and not mailer.branch_mail_ok(ids['ECE'])
        assert mailer.mute_for('student', stu['SX002']) and not mailer.mute_for('student', stu['SX001'])
        assert not mailer.mute_for('hod', stu['SX002'])
    monkeypatch.setenv('STUDENT_MAILS', 'off')            # the global switch still wins
    with app.app_context():
        assert mailer.student_mail_ok(stu['SX001']) is False
    assert 'E-mails are OFF' in admin.get('/admin/student-emails').get_data(as_text=True)
    monkeypatch.setenv('STUDENT_MAILS', 'on')
    everyone = [f"{b}:{s}" for b, s in terms]
    admin.post('/admin/student-mail-departments', data={'_csrf': get_csrf(page), 'pair': everyone})
    with app.app_context():
        assert mailer.mail_branch_ids() is None and mailer.student_mails_enabled()
    admin.post('/admin/student-mail-departments', data={'_csrf': get_csrf(page)})
    with app.app_context():
        assert mailer.mail_branch_ids() is None and not mailer.student_mails_enabled()
        db.execute('DELETE FROM mail_settings')   # the test database is shared
