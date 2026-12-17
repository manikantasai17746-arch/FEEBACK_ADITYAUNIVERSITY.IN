import io

import openpyxl
import pytest
from PIL import Image

from feedback_system import db
from feedback_system.import_data import import_timetable, delete_timetable_import
from helpers import login, token_from
from test_hod_semester_import import app, _hod

URL = '/admin/teachers/import'
ROW = [1, '0071', 'Test Teacher', None, 'Professor', 'faculty@college.edu']


@pytest.fixture()
def admin(app):
    client = app.test_client()
    login(client, '/admin/login', {'email': 'admin@college.edu', 'password': 'admin123'})
    assert URL in client.get('/admin/teachers').text
    return client


def upload(client, rows, missing_photo_row=None, padding=0):
    template = client.get('/admin/photos/import/template.xlsx')
    book = openpyxl.load_workbook(io.BytesIO(template.data))
    for row in rows:
        book.active.append(row)
    for n in range(2, len(rows) + 2):
        if n == missing_photo_row:
            continue
        image = io.BytesIO()
        Image.new('RGB', (100, 100)).save(image, 'PNG')
        image.write(bytes(padding))
        book.active.add_image(openpyxl.drawing.image.Image(image), f'D{n}')
    stream = io.BytesIO()
    book.save(stream)
    stream.seek(0)
    return client.post(URL, data={'_csrf': token_from(client, URL),
                                  'workbook': (stream, 'teachers.xlsx')}, follow_redirects=True)


def test_teacher_master_photo_limit(admin, monkeypatch):
    monkeypatch.setenv('TEACHER_PHOTO_MAX_KB', '1')
    assert '1 KB' in admin.get(URL).text
    response = upload(admin, [ROW], padding=1025)
    assert response.status_code == 422
    assert 'Row 2: The photo is too large. Maximum size is 1 KB' in response.text


def test_independent_teachers_reused_and_retained(app, admin):
    rows = [ROW, [2, 72, 'Second Teacher', None, None, 'second@college.edu']]
    response = upload(admin, rows)
    assert 'Teachers created: 2' in response.text
    assert 'Existing teachers skipped: 2' in upload(admin, rows).text
    with app.app_context():
        conn = db.get_db()
        teacher = db.query("SELECT * FROM users WHERE emp_code='0071'", one=True)
        assert teacher['designation'] == 'Professor' and teacher['role'] == 'teacher'
        assert db.query("SELECT 1 FROM employee_photos WHERE emp_code='0071'")
        assert not db.query("SELECT 1 FROM users WHERE role='student'")
        assert not db.query('SELECT 1 FROM class_sessions')
        data = ([('CSE', 'T1', 'CS1', 'Programming', '0071', 'Test Teacher', 'S001')],
                {'CSE': 'Computer Science'})
        import_timetable(app, 1, '2026-27', raw_data=data)
        assert db.query('SELECT teacher_user_id FROM class_sessions', one=True)[0] == teacher['id']
        delete_timetable_import(conn, 1, '2026-27')
        assert db.query("SELECT id FROM users WHERE emp_code='0071'", one=True)[0] == teacher['id']


@pytest.mark.parametrize('code,email', [('0071', 'another@college.edu'), ('72', 'FACULTY@college.edu'),
                                        ('72', 'invalid'), ('72', 'admin@college.edu')])
def test_invalid_import_saves_nothing(app, admin, code, email):
    assert upload(admin, [ROW, [2, code, 'Other', None, None, email]]).status_code == 422
    with app.app_context():
        assert not db.query("SELECT id FROM users WHERE role='teacher'")


def test_only_admin_with_csrf(app, admin):
    _, hod = _hod(app)
    assert hod.get(URL).status_code == 403
    assert admin.post(URL).status_code == 400


def test_photo_conflict_rolls_back_teacher_creation(app, admin):
    with app.app_context():
        db.execute("""INSERT INTO employee_photos(emp_code, filename, mime, data, size_bytes)
                      VALUES('0071', 'saved.png', 'image/png', ?, 3)""", (b'old',))
    assert upload(admin, [ROW]).status_code == 422
    with app.app_context():
        assert not db.query("SELECT id FROM users WHERE role='teacher'")
        assert db.query("SELECT data FROM employee_photos WHERE emp_code='0071'", one=True)[0] == b'old'


def test_missing_photo_blocks_entire_batch(app, admin):
    rows = [ROW, [2, 72, 'Second Teacher', None, None, 'second@college.edu']]
    response = upload(admin, rows, missing_photo_row=3)
    assert response.status_code == 422
    assert 'Row 3: photo required' in response.text
    with app.app_context():
        assert not db.query("SELECT id FROM users WHERE role='teacher'")
        assert not db.query('SELECT 1 FROM employee_photos')
