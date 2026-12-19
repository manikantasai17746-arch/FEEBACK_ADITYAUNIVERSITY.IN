from feedback_system import db, services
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
    monkeypatch.setattr(services, 'student_sessions', lambda uid: [row])
    monkeypatch.setattr(services, 'student_forms', lambda uid: [
        dict(row, phase='phase1', category='lab', submission_id=1,
             submitted_at='2026-12-18T08:15:00'),
        dict(row, phase='phase2', category='main', submission_id=None, submitted_at=None),
    ])
    detail = client.get(path).text
    assert '1 of 2' in detail and 'Demo Teacher' in detail
    assert 'Phase 1' in detail and 'Phase 2' in detail and '>Lab<' in detail
    assert '18 Dec 2026' in detail and '>Pending<' in detail
    assert app.test_client().get(path).status_code in (302, 401, 403)
