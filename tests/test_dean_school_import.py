"""School-based Dean import: the admin gives a school code + name only; the Dean then
imports HODs with any department code and the departments are created under the school."""
from io import BytesIO

from feedback_system import db, mailer
from helpers import get_csrf, login_as_test_user
from test_photo_import_no_limit import _admin, _app

ADMIN_URL = '/admin/accounts/hod-dean/import'
DEAN_URL = '/dean/hods/import'


def _post_csv(client, url, csv, page):
    tok = get_csrf(client.get(page).get_data(as_text=True))
    return client.post(url, data={'_csrf': tok, 'csv_file': (BytesIO(csv.encode()), 'x.csv')},
                       content_type='multipart/form-data')


def _dean_csv(*rows):
    head = 'role,employee_id,full_name,official_email,designation,school_code,school_name,active\n'
    return head + ''.join(rows)


def _setup(monkeypatch):
    monkeypatch.setattr(mailer, 'send_email', lambda *a, **k: True)
    app = _app()
    admin = _admin(app)
    r = _post_csv(admin, ADMIN_URL, _dean_csv(
        'dean,SD001,Dean One,d1@college.edu,Dean,SOC,School of Computing,1\n',
        'dean,SD002,Dean Two,d2@college.edu,Dean,SOE,School of Engineering,1\n'),
        '/admin/accounts/hod-dean')
    assert r.status_code == 302
    return app


def _dean_client(app, emp):
    with app.app_context():
        db.execute('UPDATE users SET must_change_password=0, onboarding_complete=1, '
                   'email_verified=1 WHERE emp_code=?', (emp,))
    c = app.test_client()
    login_as_test_user(c, 'dean', emp)
    return c


def test_admin_imports_dean_with_school_only(monkeypatch):
    app = _setup(monkeypatch)
    with app.app_context():
        d = db.query("SELECT id, school_code, school_name FROM users WHERE emp_code='SD001'",
                     one=True)
        assert (d['school_code'], d['school_name']) == ('SOC', 'School of Computing')
        assert not db.query('SELECT 1 FROM user_department_scopes WHERE user_id=?', (d['id'],))


def test_school_name_must_match_existing_school_code(monkeypatch):
    app = _setup(monkeypatch)
    admin = _admin(app)
    r = _post_csv(admin, ADMIN_URL, _dean_csv(
        'dean,SD003,Dean Three,d3@college.edu,Dean,SOC,Something Else,1\n'),
        '/admin/accounts/hod-dean')
    assert r.status_code == 302
    with app.app_context():
        assert not db.query("SELECT 1 FROM users WHERE emp_code='SD003'")


def test_dean_hod_import_creates_departments_under_school(monkeypatch):
    app = _setup(monkeypatch)
    dean = _dean_client(app, 'SD001')
    csv = ('employee_id,full_name,official_email,designation,department_codes,'
           'department_names,active\n'
           'SH001,Hod A,ha@college.edu,HOD,CSE|AIML,Computer Science|AI and ML,1\n'
           'SH002,Hod B,hb@college.edu,HOD,BCA,,1\n')
    r = _post_csv(dean, DEAN_URL, csv, '/dean/hods')
    assert r.status_code == 302
    with app.app_context():
        rows = {b['code']: b for b in db.query('SELECT code, name, school_code FROM branches')}
        assert rows['CSE']['school_code'] == 'SOC' and rows['CSE']['name'] == 'Computer Science'
        assert rows['AIML']['name'] == 'AI and ML'
        assert rows['BCA']['name'] == 'BCA' and rows['BCA']['school_code'] == 'SOC'
        dean_id = db.query("SELECT id FROM users WHERE emp_code='SD001'", one=True)['id']
        scoped = {r['code'] for r in db.query(
            'SELECT b.code FROM user_department_scopes s JOIN branches b ON b.id=s.branch_id '
            'WHERE s.user_id=?', (dean_id,))}
        assert scoped == {'CSE', 'AIML', 'BCA'}
        hod = db.query("SELECT id, school_code FROM users WHERE emp_code='SH001'", one=True)
        assert hod['school_code'] == 'SOC'
        assert db.query('SELECT 1 FROM dean_hod_assignments WHERE dean_user_id=? AND hod_user_id=?',
                        (dean_id, hod['id']))
        assert len(db.query('SELECT 1 FROM user_department_scopes WHERE user_id=?',
                            (hod['id'],))) == 2


def test_other_school_cannot_take_a_department(monkeypatch):
    app = _setup(monkeypatch)
    csv = ('employee_id,full_name,official_email,designation,department_codes,active\n'
           'SH010,Hod X,hx@college.edu,HOD,CSE,1\n')
    assert _post_csv(_dean_client(app, 'SD001'), DEAN_URL, csv, '/dean/hods').status_code == 302
    csv2 = csv.replace('SH010', 'SH011').replace('hx@', 'hy@')
    assert _post_csv(_dean_client(app, 'SD002'), DEAN_URL, csv2, '/dean/hods').status_code == 302
    with app.app_context():
        assert db.query("SELECT 1 FROM users WHERE emp_code='SH010'")
        assert not db.query("SELECT 1 FROM users WHERE emp_code='SH011'")


def test_legacy_department_codes_csv_still_works(monkeypatch):
    monkeypatch.setattr(mailer, 'send_email', lambda *a, **k: True)
    app = _app()
    with app.app_context():
        db.execute("INSERT INTO branches(code, name) VALUES('CSE','Computer Science')")
    r = _post_csv(_admin(app), ADMIN_URL,
                  'role,employee_id,full_name,official_email,designation,department_codes,active\n'
                  'dean,LG001,Old Dean,old@college.edu,Dean,CSE,1\n', '/admin/accounts/hod-dean')
    assert r.status_code == 302
    with app.app_context():
        u = db.query("SELECT id, school_code FROM users WHERE emp_code='LG001'", one=True)
        assert u['school_code'] is None
        assert db.query('SELECT 1 FROM user_department_scopes WHERE user_id=?', (u['id'],))


def test_admin_adds_imported_teacher_as_dean(monkeypatch):
    from feedback_system.auth import _existing_user
    from feedback_system.import_data import import_timetable
    from feedback_system.security import employee_email_in_use

    app = _setup(monkeypatch)
    admin = _admin(app)
    data = ([('CSE', 'A', 'CS1', 'Programming', 'FA101', 'Faculty One', 'S001')],
            {'CSE': 'Computer Science'})
    with app.app_context():
        import_timetable(app, 1, '2026-27', raw_data=data)
        teacher = _existing_user('FA101', 'teacher')
        db.execute("UPDATE users SET email='faculty@college.edu' WHERE id=?", (teacher['id'],))
        db.get_db().commit()

    def add(email):
        csv = _dean_csv(f'dean,FA101,Faculty One,{email},Dean,SOM,School of Management,1\n')
        return _post_csv(admin, ADMIN_URL, csv, '/admin/accounts/hod-dean')

    add('wrong@college.edu')
    with app.app_context():
        assert not _existing_user('FA101', 'dean')
    assert add('faculty@college.edu').status_code == 302
    add('faculty@college.edu')
    with app.app_context():
        dean = _existing_user('FA101', 'dean')
        assert dean['school_code'] == 'SOM'
        assert dean['id'] != teacher['id']
        assert dean['password_hash'] != teacher['password_hash']
        assert _existing_user('FA101', 'teacher')['password_hash'] == teacher['password_hash']
        assert len(db.query("SELECT id FROM users WHERE emp_code='FA101'")) == 2
        for uid in [teacher['id'], dean['id']]:
            assert not employee_email_in_use('faculty@college.edu', uid)
            assert employee_email_in_use('d1@college.edu', uid)
        import_timetable(app, 2, '2026-27', raw_data=data)
        assert [r[0] for r in db.query('SELECT teacher_user_id FROM class_sessions')] == [teacher['id']] * 2


def test_school_imports_send_separate_outlook_and_gmail_messages(monkeypatch):
    from unittest.mock import MagicMock
    smtp = MagicMock()
    smtp.return_value.__enter__.return_value.send_message.return_value = {}
    monkeypatch.setattr(mailer.smtplib, 'SMTP_SSL', smtp)
    monkeypatch.setenv('MAIL_USER', 'portal@example.org')
    monkeypatch.setenv('MAIL_APP_PASSWORD', 'fake')
    monkeypatch.setenv('SMTP_PORT', '465')
    app = _app()
    admin = _admin(app)
    result = _post_csv(admin, ADMIN_URL, _dean_csv(
        'dean,SD001,Dean One,d1@gmail.com,Dean,SOC,School of Computing,1\n',
        'dean,SD002,Dean Two,d2@outlook.com,Dean,SOE,School of Engineering,1\n'),
        '/admin/accounts/hod-dean')
    assert result.status_code == 302
    dean = _dean_client(app, 'SD001')
    csv = ('employee_id,full_name,official_email,designation,department_codes,department_names,active\n'
           'SH001,Hod A,ha@outlook.com,HOD,CSE,Computing,1\n'
           'SH002,Hod B,hb@college.edu,HOD,BCA,Applications,1\n')
    assert _post_csv(dean, DEAN_URL, csv, '/dean/hods').status_code == 302
    assert smtp.call_count == 2
    relay = smtp.return_value.__enter__.return_value
    assert relay.login.call_count == 2
    messages = [call.args[0] for call in relay.send_message.call_args_list]
    assert [str(m['To']) for m in messages] == [
        'd1@gmail.com', 'd2@outlook.com', 'ha@outlook.com', 'hb@college.edu']
    assert len({m['Message-ID'] for m in messages}) == 4
    for m, emp in zip(messages, ['SD001', 'SD002', 'SH001', 'SH002']):
        assert m['Date'] and not m['Cc'] and not m['Bcc']
        text = m.get_body(preferencelist=('plain',)).get_content()
        assert emp in text and text.count('Temporary password') == 1


ADD_URL = '/admin/accounts/hod-dean/add-dean'


def _add_one(client, **over):
    data = {'employee_id': 'SD010', 'full_name': 'Single Dean', 'official_email': 'sd10@college.edu',
            'designation': '', 'school_code': 'SOC', 'school_name': 'School of Computing'}
    data.update(over)
    tok = get_csrf(client.get('/admin/accounts/hod-dean').get_data(as_text=True))
    return client.post(ADD_URL, data={'_csrf': tok, **data})


def test_admin_adds_one_dean_from_the_form(monkeypatch):
    sent = []
    monkeypatch.setattr(mailer, 'send_email', lambda *a, **k: sent.append(a) or True)
    app = _app()
    admin = _admin(app)
    assert _add_one(admin).status_code == 302
    with app.app_context():
        d = db.query("SELECT role, name, designation, school_code, is_active FROM users "
                     "WHERE emp_code='SD010'", one=True)
        assert (d['role'], d['name'], d['designation'], d['school_code'], d['is_active']) == \
            ('dean', 'Single Dean', 'Dean', 'SOC', 1)
    assert sent                                         # temporary password was e-mailed
    _add_one(admin)                                     # same ID again: rejected, no duplicate
    _add_one(admin, employee_id='SD011', official_email='sd11@college.edu',
             school_name='A Different Name')            # school code already used: rejected
    _add_one(admin, employee_id='SD012,x\nrole', official_email='sd12@college.edu')
    with app.app_context():
        assert db.query("SELECT COUNT(*) AS n FROM users WHERE emp_code='SD010'",
                        one=True)['n'] == 1
        assert not db.query("SELECT 1 FROM users WHERE emp_code IN ('SD011') OR emp_code LIKE 'SD012%'")


def test_add_one_dean_needs_admin_login():
    client = _app().test_client()
    assert client.post(ADD_URL, data={'employee_id': 'X'}).status_code in (302, 400, 401, 403)
