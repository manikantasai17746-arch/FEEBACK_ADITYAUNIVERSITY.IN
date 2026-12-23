from feedback_system import db, services
from test_semester_lifecycle import app, archive, load, make_form, session_of, answer
from helpers import login_as_test_user
from test_photo_import_no_limit import _admin, _app


def test_student_directory_and_detail(monkeypatch):
    app = _app()
    client = _admin(app)
    with app.app_context():
        uid = db.execute_returning_id(
            "INSERT INTO users(role,username,roll,name,password_hash) "
            "VALUES('student','demo','26B11BC001','Demo','x')"
        )
    page = client.get('/admin/students?q=26B11').text
    path = f'/admin/students/{uid}?q=26B11'
    assert f'href="{path}"' in page
    assert 'More actions for 26B11BC001' in page
    assert 'TC / remove' in page and 'Reset authenticator' in page and 'Clear email' in page
    assert page.count('onsubmit="return confirm(') >= 2
    empty = client.get(path).text
    assert '0 of 0' in empty
    assert 'href="/admin/students?q=26B11"' in empty
    row = dict(period_no=1, subject_name='Algebra', subject_code='M1',
               teacher_name='Demo Teacher', timetable='T1', status='open')
    monkeypatch.setattr(services, 'student_terms', lambda uid: [dict(row, timetable_id=1,
                        semester=1, academic_year='2026-27', branch='CSE', term_rank=1, archived=0)])
    monkeypatch.setattr(services, 'student_sessions', lambda uid, *, timetable_id: [row])
    monkeypatch.setattr(services, 'student_forms', lambda uid, *, timetable_id: [
        dict(row, phase='phase1', category='lab', submission_id=1,
             submitted_at='2026-12-18T08:15:00'),
        dict(row, phase='phase2', category='main', submission_id=None, submitted_at=None),
    ])
    detail = client.get(path).text
    assert '1 of 2' in detail and 'Demo Teacher' in detail
    assert 'Phase 1' in detail and 'Phase 2' in detail and '>Lab<' in detail
    assert '18 Dec 2026' in detail and '>Pending<' in detail
    assert app.test_client().get(path).status_code in (302, 401, 403)


def test_semester_picker_and_single_student_row(app):
    client = app.test_client()
    login_as_test_user(client, 'admin', 'admin@college.edu')
    year = '2026-27'
    roll = 'DEMO001'
    load(app, 1, year, [('T1', 'Algebra', 'T1', roll)])
    sid = session_of(app, 1, year)
    fid = make_form(app, sid)
    answer(app, sid, fid, roll)
    with app.app_context():
        admin_id = db.query("SELECT id FROM users WHERE role='admin'", one=True)['id']
        services.set_form_status(fid, 'closed', admin_id)
    archive(app, 1, year)
    load(app, 2, year, [('T1', 'Calculus', 'T1', roll)])
    archive(app, 2, year)
    with app.app_context():
        row, = services.students_list('demo001')
        assert row['semester'] == 2 and row['archived']
        uid = row['id']
        old = services.student_terms(uid)[1]['timetable_id']
    path = f'/admin/students/{uid}'
    assert '(Current)' not in client.get(path).text
    load(app, 3, '2027-28', [('T1', 'Networks', 'T1', roll)])
    make_form(app, session_of(app, 3, '2027-28'))
    load(app, 3, '2027-28', [('Other', 'Physics', 'T2', 'DEMO002')], dept='ECE')
    with app.app_context():
        row, = services.students_list('demo001')
        assert row['semester'] == 3 and not row['archived']
        assert services.students_count('demo001', row['branch_id']) == 1
        other, = services.students_list('demo002')
        assert services.students_count('demo001', other['branch_id']) == 0
    directory = client.get('/admin/students?q=demo001').text
    assert directory.count('class="sa-roll"') == 1
    assert '2027-28' in directory and '2026-27' not in directory
    current = client.get(path).text
    assert 'Networks' in current and '0 of 1' in current and '(Current)' in current
    assert 'Algebra' not in current and 'Calculus' not in current
    previous = client.get(path, query_string={'timetable_id': old, 'view': 'feedback'}).text
    assert 'Algebra' in previous and '1 of 1' in previous and '(Archived)' in previous
    assert 'Networks' not in previous and 'Calculus' not in previous
    assert 'aria-controls="feedback-list" checked' in previous
    assert client.get(path, query_string={'timetable_id': other['timetable_id']}).status_code == 404
    assert client.get(path+'?timetable_id=bad').status_code == 404
    with app.app_context():
        db.execute('UPDATE enrollments SET is_deleted=1 WHERE timetable_id=?', (row['timetable_id'],))
        assert services.students_list(roll)[0]['semester'] == 2
    assert client.get(path, query_string={'timetable_id': row['timetable_id']}).status_code == 404
