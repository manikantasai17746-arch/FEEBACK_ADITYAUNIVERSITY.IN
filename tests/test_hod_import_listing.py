"""The HOD import page lists the data already imported for the HOD's own department."""
from io import BytesIO

import openpyxl

from feedback_system import db
from test_hod_semester_import import (CSE, _book, _hod, _send, app)  # noqa: F401


def test_empty_state_then_listing_after_import(app):  # noqa: F811
    _uid, client = _hod(app)
    r = client.get('/hod/import')
    assert b'Imported data' in r.data and b'Nothing has been imported' in r.data
    assert b'>Import &amp; Archive Sem</a>' in r.data
    assert b'<h1>Import and Archive</h1>' in r.data

    r = _send(client, _book(CSE))                      # import form's own response
    assert b'Import complete' in r.data
    assert b'Semester 4' in r.data and b'2026-27' in r.data
    assert b'Nothing has been imported' not in r.data

    page = client.get('/hod/import').data.decode()      # and on a fresh visit
    assert 'imp-active' in page and 'T1' in page


def test_semester_counts_shared_faculty_once_and_respects_allocations(app):  # noqa: F811
    uid, client = _hod(app)
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = 'CSE'
    sheet.append(['Time Table', 'Course Code', 'Course Name', 'Emp.Code', 'Emp.Name',
                  'Roll.No', 'Lab', 'Second Emp.Code', 'Second Emp.Name'])
    for i in (1, 2):
        sheet.append([f'T{i}', f'C{i}', f'Course {i}', '9001', 'Main', f'26A00{i}',
                      'YES', '9002', 'Second'])
    buf = BytesIO()
    book.save(buf)
    assert _send(client, buf.getvalue()).status_code == 200
    page = client.get('/hod/import').get_data(as_text=True)
    assert '<b>2</b> Timetables' in page and '<b>2</b> Students' in page
    assert '<b>2</b> Subjects' in page and '<b>1</b> Theory faculty' in page
    assert '<b>1</b> Second faculty' in page
    with app.app_context():
        db.execute("""INSERT INTO hod_allocations(hod_user_id, academic_year_id, branch_id,
                      semester_id, timetable_id)
                      SELECT ?, academic_year_id, branch_id, semester_id, id
                      FROM timetables WHERE code='T1'""", (uid,))
    page = client.get('/hod/import').get_data(as_text=True)
    assert '<b>1</b> Subjects' in page and '<b>1</b> Students' in page
    assert '>T1</th>' in page and '>T2</th>' not in page
    path = '/hod/import/teacher-assignments.xlsx'
    assert path in page
    response = client.get(path)
    assert response.status_code == 200 and 'no-store' in response.headers['Cache-Control']
    sheet = openpyxl.load_workbook(BytesIO(response.data)).active
    assert sheet.max_row == 2 and sheet.freeze_panes == 'E2'
    assert sheet['D2'].value == 'T1' and sheet['H2'].value == '9001'
    assert sheet['J2'].value == 'YES' and sheet['L2'].value == '9002'
    assert sheet['M2'].value == 'Second'
    _, other = _hod(app, code='OTHER', dept='ECE')
    assert other.get(path).status_code == 302


def test_roll_lists_match_enrollments_and_timetable_scope(app):
    uid, client = _hod(app)
    data = {'CSE': [('T1', '9001', '26A002'), ('T1', '9001', '26A001'),
                    ('T2', '9001', '26A003')]}
    assert b'Import complete' in _send(client, _book(data)).data
    # Simulate an existing shared enrollment without changing import validation.
    with app.app_context():
        db.execute('''INSERT INTO enrollments(student_user_id, timetable_id, semester_id, academic_year_id)
                      SELECT u.id, t.id, t.semester_id, t.academic_year_id
                      FROM users u CROSS JOIN timetables t WHERE u.roll='26A001' AND t.code='T2' ''')
    url = '/hod/import/student-rolls/4?year=2026-27'
    page = client.get('/hod/import').text
    assert url in page and '26A001' not in page
    dialog = page.split('<dialog id="imp-rolls"', 1)[1].split('</dialog>', 1)[0]
    assert '<form method="dialog" data-no-loader>' in dialog
    response = client.get(url)
    assert response.json == {'rolls': ['26A001', '26A002', '26A003']}
    assert response.cache_control.no_store
    assert client.get(url.replace('2026-27', '2025-26')).json['rolls'] == []
    assert client.get(url + '&timetable=bad').status_code == 400
    with app.app_context():
        tid = db.query("SELECT id FROM timetables WHERE code='T2'", one=True)['id']
    section = url + f'&timetable={tid}'
    assert client.get(section).json['rolls'] == ['26A001', '26A003']
    _, other = _hod(app, code='OTHER', dept='ECE')
    assert other.get(section).json['rolls'] == []
    with app.app_context():
        db.execute("""INSERT INTO hod_allocations(hod_user_id, academic_year_id, branch_id,
                      semester_id, timetable_id)
                      SELECT ?, academic_year_id, branch_id, semester_id, id
                      FROM timetables WHERE code='T1'""", (uid,))
    assert client.get(section).json['rolls'] == []
    assert client.get(url).json['rolls'] == ['26A001', '26A002']


def test_assignment_download_multiple_second_faculty(app):
    _, client = _hod(app)
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = 'CSE'
    sheet.append(['Time Table', 'Course Code', 'Course Name', 'Emp.Code', 'Emp.Name',
                  'Roll.No', 'Lab', 'Course Type', 'Second Emp.Code', 'Second Emp.Name'])
    sheet.append(['T1', 'C1', 'Coding', '9001', 'Teacher', '26A001', 'YES', 'L',
                  '9002;9003', 'Alpha;Beta'])
    buf = BytesIO()
    book.save(buf)
    assert b'Import complete' in _send(client, buf.getvalue()).data
    response = client.get('/hod/import/teacher-assignments.xlsx')
    result = openpyxl.load_workbook(BytesIO(response.data)).active
    assert result.max_row == 2 and result['K2'].value == 'L'
    assert result['L2'].value == '9002; 9003' and result['M2'].value == 'Alpha; Beta'
    assert b'26A001' not in str(list(result.values)).encode()


def test_listing_shows_archived_badge_and_stays_in_department(app):  # noqa: F811
    _uid, client = _hod(app)
    _send(client, _book(CSE))
    with app.app_context():
        row = db.query(
            'SELECT t.academic_year_id AS ay, t.semester_id AS sem, t.branch_id AS br '
            'FROM timetables t', one=True)
        db.execute("INSERT INTO semester_lifecycle(academic_year_id, semester_id, branch_id, "
                   "status) VALUES(?,?,?, 'archived')", (row['ay'], row['sem'], row['br']))
    page = client.get('/hod/import').data.decode()
    assert 'imp-archived' in page and 'imp-active' not in page
    assert '/hod/import/teacher-assignments.xlsx' not in page
    assert client.get('/hod/import/teacher-assignments.xlsx').status_code == 302

    # A second HOD from another department sees none of it.
    _uid2, other = _hod(app, code='HOD2', dept='ECE')
    assert b'Nothing has been imported' in other.get('/hod/import').data


# --------------------------------------------------------------------------- #
# Archive button stays disabled until Phase 1 and Phase 2 are completed
# --------------------------------------------------------------------------- #
def _term_token(app):
    with app.app_context():
        r = db.query('SELECT academic_year_id AS ay, semester_id AS sem, branch_id AS br '
                     'FROM timetables', one=True)
        return f"{r['ay']}-{r['sem']}-{r['br']}"


def _add_form(app, phase, status):
    with app.app_context():
        r = db.query('SELECT t.id AS tt, t.academic_year_id AS ay, t.semester_id AS sem, '
                     't.branch_id AS br, cs.id AS sid FROM timetables t '
                     'JOIN class_sessions cs ON cs.timetable_id=t.id', one=True)
        fid = db.insert_id(
            "INSERT INTO feedback_forms(title, phase, status, academic_year_id, semester_id, "
            "branch_id, timetable_id, session_id) VALUES(?,?,?,?,?,?,?,?)",
            (f'{phase} form', phase, status, r['ay'], r['sem'], r['br'], r['tt'], r['sid']))
        db.execute('INSERT INTO form_sessions(form_id, session_id) VALUES(?,?)',
                   (fid, r['sid']))
        db.get_db().commit()


def _archive(client, token):
    from helpers import token_from
    return client.post('/hod/import/archive', data={
        '_csrf': token_from(client, '/hod/import'), 'term': token}, follow_redirects=True)


def test_archive_button_is_disabled_until_both_phases_completed(app):  # noqa: F811
    _uid, client = _hod(app)
    _send(client, _book(CSE))
    page = client.get('/hod/import').data.decode()
    assert 'Phase 1 pending' in page and 'Phase 2 pending' in page
    assert 'imp-archive-btn" type="submit" disabled' in page

    _add_form(app, 'phase1', 'closed')                       # only Phase 1 done
    page = client.get('/hod/import').data.decode()
    assert 'Phase 1 completed' in page and 'Phase 2 pending' in page
    assert 'imp-archive-btn" type="submit" disabled' in page

    _add_form(app, 'phase2', 'closed')                       # both done
    page = client.get('/hod/import').data.decode()
    assert 'Phase 2 completed' in page
    assert 'imp-archive-btn" type="submit" disabled' not in page


def test_archive_is_refused_on_the_server_until_ready(app):  # noqa: F811
    _uid, client = _hod(app)
    _send(client, _book(CSE))
    token = _term_token(app)
    r = _archive(client, token)                               # forced POST, not ready
    assert b'cannot be archived yet' in r.data and b'Phase 1 is not completed' in r.data
    assert 'imp-archived' not in client.get('/hod/import').data.decode()

    _add_form(app, 'phase1', 'closed')
    _add_form(app, 'phase2', 'open')                          # still open -> blocked
    assert b'cannot be archived yet' in _archive(client, token).data

    with app.app_context():
        db.execute("UPDATE feedback_forms SET status='closed'")
    r = _archive(client, token)
    assert b'Archived:' in r.data
    page = client.get('/hod/import').data.decode()
    assert 'imp-archived' in page and 'Archived' in page


def test_hod_cannot_archive_another_departments_semester(app):  # noqa: F811
    _uid, client = _hod(app)
    _send(client, _book(CSE))
    _add_form(app, 'phase1', 'closed')
    _add_form(app, 'phase2', 'closed')
    token = _term_token(app)
    _uid2, other = _hod(app, code='HOD2', dept='ECE')
    r = _archive(other, token)
    assert b'only archive semesters of your own department' in r.data
    assert 'imp-archived' not in client.get('/hod/import').data.decode()
