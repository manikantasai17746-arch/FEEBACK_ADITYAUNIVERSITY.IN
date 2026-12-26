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


def upload(client, rows, missing_photo_row=None, padding=0, **options):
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
    return client.post(URL, data={**options, '_csrf': token_from(client, URL),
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


def test_waiting_photo_is_kept_for_the_new_teacher(app, admin):
    with app.app_context():
        db.execute("""INSERT INTO employee_photos(emp_code, filename, mime, data, size_bytes)
                      VALUES('0071', 'saved.png', 'image/png', ?, 3)""", (b'old',))
    assert upload(admin, [ROW]).status_code == 200
    with app.app_context():
        assert db.query("SELECT id FROM users WHERE emp_code='0071' AND role='teacher'")
        assert db.query("SELECT data FROM employee_photos WHERE emp_code='0071'", one=True)[0] == b'old'


def test_photo_is_optional_for_new_teachers(app, admin):
    rows = [ROW, [2, 72, 'Second Teacher', 'no-photo.jpg', None, 'second@college.edu']]
    response = upload(admin, rows, missing_photo_row=3)
    assert 'Teachers created: 2' in response.text
    assert 'have a photo (1)' in response.text and 'Second Teacher' in response.text
    with app.app_context():
        assert db.query("SELECT id FROM users WHERE emp_code='72' AND role='teacher'")
        assert not db.query("SELECT 1 FROM employee_photos WHERE emp_code='72'")
        assert db.query("SELECT 1 FROM employee_photos WHERE emp_code='0071'")


def test_unified_import_modes(admin):
    for mode in ('add', 'update', 'both'):
        page = admin.get(URL + '?mode=' + mode)
        assert page.status_code == 200
        assert f'name="mode" value="{mode}"' in page.text
        assert '/admin/photos/import/template.xlsx' in page.text
        assert ('name="overwrite"' in page.text) == (mode != 'add')
    assert upload(admin, [ROW], mode='invalid').status_code == 400
    assert upload(admin, [ROW], mode='update').status_code == 200
    assert 'Teachers created: 1' in upload(admin, [ROW], mode='add').text


def test_combined_import_preserves_and_replaces(app, admin):
    upload(admin, [ROW])
    with app.app_context():
        db.execute("UPDATE employee_photos SET data=? WHERE emp_code='0071'", (b'original',))
        db.execute("UPDATE users SET email_verified=1 WHERE emp_code='0071'")
    existing = [1, '0071', '', None, 'Lecturer', 'updated@college.edu']
    new = [2, '0072', 'New Teacher', None, None, 'new@college.edu']
    result = upload(admin, [existing, new], mode='both')
    assert 'Teachers created: 1. Updated: 1' in result.text
    with app.app_context():
        t = db.query("SELECT * FROM users WHERE emp_code='0071'", one=True)
        assert t['designation'] == 'Lecturer' and t['name'] == ROW[2]
        assert t['email'] == ROW[5] and t['email_verified'] == 1
        assert db.query("SELECT data FROM employee_photos WHERE emp_code='0071'", one=True)[0] == b'original'
    assert 'Updated: 1' in upload(admin, [existing], mode='both', overwrite='1', update_emails='1').text
    with app.app_context():
        t = db.query("SELECT * FROM users WHERE emp_code='0071'", one=True)
        assert t['email'] == existing[5] and t['email_verified'] == 0
        assert db.query("SELECT data FROM employee_photos WHERE emp_code='0071'", one=True)[0] != b'original'
    partial = [1, '0071', None, None, 'Professor', None]
    assert 'Updated: 1' in upload(admin, [partial], mode='both', missing_photo_row=2).text


def test_combined_import_rolls_back_updates(app, admin):
    upload(admin, [ROW])
    existing = [1, '0071', None, None, 'Lecturer', 'updated@college.edu']
    invalid = [2, '0072', 'New Teacher', None, None, None]   # no email
    response = upload(admin, [existing, invalid], mode='both', missing_photo_row=3, update_emails='1')
    assert response.status_code == 422 and 'No changes saved' in response.text
    with app.app_context():
        t = db.query("SELECT * FROM users WHERE emp_code='0071'", one=True)
        assert t['email'] == ROW[5] and t['designation'] == ROW[4]
        assert not db.query("SELECT id FROM users WHERE emp_code='0072'")


def test_old_photo_heading_is_still_accepted(admin):
    book = openpyxl.Workbook()
    book.active.append(['S.No', 'Emp.Code', 'Emp.Name', 'Photo', 'Designation', 'Email'])
    book.active.append(ROW)
    stream = io.BytesIO()
    book.save(stream)
    stream.seek(0)
    response = admin.post(URL, data={'_csrf': token_from(admin, URL),
                                     'workbook': (stream, 'teachers.xlsx')}, follow_redirects=True)
    assert 'Teachers created: 1' in response.text


def test_verification_export_lists_every_imported_employee(admin):
    upload(admin, [ROW, [2, '0072', '=cmd', None, 'Lecturer', 'second@college.edu']])
    response = admin.get('/admin/teachers/verify.xlsx')
    assert response.status_code == 200
    assert 'employees_for_verification.xlsx' in response.headers['Content-Disposition']
    sheet = openpyxl.load_workbook(io.BytesIO(response.data)).active
    rows = list(sheet.iter_rows(values_only=True))
    assert rows[0][:3] == ('S.No', 'Emp.Code', 'Emp.Name')
    assert rows[0][-2:] == ('College check (Correct / Wrong)', 'Correction')
    found = {r[1]: r for r in rows[1:]}
    assert found['0071'][2] == 'Test Teacher' and found['0071'][4] == 'Professor'
    assert found['0072'][2] == '=cmd'
    assert found['0071'][5] == 'faculty@college.edu' and found['0071'][8] == 'Active'
    assert found['0071'][7] == 'Yes' and len(sheet._images) == 2   # one picture per employee
    assert all(not str(r[2]).startswith('=') or sheet.cell(i + 2, 3).data_type == 's'
               for i, r in enumerate(rows[1:]))
    assert admin.get('/admin/teachers').text.count('/admin/teachers/verify.xlsx') == 1
