"""Faculty Details list (PDF / Excel): counts, scope, sorting, designation import."""
import io
import os
import tempfile

import pytest

from feedback_system import create_app, db, faculty_directory, photos
from feedback_system.security import hash_password


@pytest.fixture()
def app():
    tmp = tempfile.mkdtemp(prefix='ffs-faculty-')
    return create_app({
        'TESTING': True, 'DATABASE': os.path.join(tmp, 'test.db'), 'DATABASE_URL': None,
        'SECRET_KEY': 'test-secret-faculty', 'AUTO_IMPORT': False,
        'ADMIN_EMAIL': 'admin@college.edu', 'ADMIN_PASSWORD': 'admin123',
        'REQUIRE_ACCOUNT_SETUP': False,
    })


def _insert(sql, args):
    db.execute(sql, args)
    table = sql.split()[2].split('(')[0]
    return db.query(f'SELECT MAX(rowid) AS i FROM {table}', one=True)['i']


def _user(role, emp, name=None, designation=None, active=1):
    return _insert("""INSERT INTO users(role, username, emp_code, name, designation,
                      password_hash, is_active, onboarding_complete) VALUES(?,?,?,?,?,?,?,1)""",
                   (role, f'{role}-{emp}', emp, name or f'Name {emp}', designation,
                    hash_password('pass12345'), active))


def _semester(number):
    row = db.query('SELECT id FROM semesters WHERE number=?', (number,), one=True)
    return row['id'] if row else _insert(
        'INSERT INTO semesters(number, label) VALUES(?,?)', (number, f'Semester {number}'))


def _year(name):
    row = db.query('SELECT id FROM academic_years WHERE name=?', (name,), one=True)
    return row['id'] if row else _insert(
        'INSERT INTO academic_years(name) VALUES(?)', (name,))


_counter = [0]


def _teach(branch, teacher, subject, year, sem, section='T1', code=None):
    """One class session: ``teacher`` teaches ``subject`` to one section in a term."""
    _counter[0] += 1
    tt = db.query("""SELECT id FROM timetables WHERE branch_id=? AND semester_id=?
                     AND academic_year_id=? AND code=?""",
                  (branch, _semester(sem), _year(year), section), one=True)
    tt = tt['id'] if tt else _insert(
        'INSERT INTO timetables(branch_id, semester_id, academic_year_id, code, name) '
        'VALUES(?,?,?,?,?)', (branch, _semester(sem), _year(year), section, section))
    return _insert("""INSERT INTO class_sessions(timetable_id, subject_code, subject_name,
                      teacher_user_id) VALUES(?,?,?,?)""",
                   (tt, code or f'S{_counter[0]}', subject, teacher))


@pytest.fixture()
def data(app):
    with app.app_context():
        cse = _insert('INSERT INTO branches(code, name) VALUES(?,?)',
                      ('CSE', 'Computer Science and Engineering'))
        ece = _insert('INSERT INTO branches(code, name) VALUES(?,?)',
                      ('ECE', 'Electronics and Communication'))
        hod_teacher = _user('teacher', 'T1', 'Dr Head', 'Assoc. Prof. & HoD')
        prof = _user('teacher', 'T2', 'Dr Prof', 'Professor')
        asst = _user('teacher', 'T3', 'Asst Person', 'Asst. Professor')
        nodesig = _user('teacher', 'T4', 'No Desig')
        left = _user('teacher', 'T5', 'Left Person', 'Asst. Professor', active=0)
        # Java: three terms (one with two sections), one repeat spelling
        _teach(cse, asst, 'Java Programming', '2023-24', 3, 'T1')
        _teach(cse, asst, 'Java Programming', '2023-24', 3, 'T2')        # same term, 2nd section
        _teach(cse, asst, 'java  programming', '2024-25', 3)
        _teach(cse, asst, 'Java Programming', '2025-26', 3)
        _teach(cse, asst, 'Python', '2025-26', 4)
        _teach(cse, hod_teacher, 'Theory of Computation', '2025-26', 5)
        _teach(cse, prof, 'Cloud Computing', '2025-26', 5)
        _teach(cse, nodesig, 'DBMS', '2025-26', 4)
        _teach(cse, left, 'Ghost Course', '2025-26', 4)
        _teach(ece, asst, 'Signals', '2025-26', 3)                      # same person, other dept
        hod = _user('hod', 'H1')
        dean = _user('dean', 'D1')
        # HOD / Dean can see CSE only
        db.execute('INSERT INTO user_department_scopes(user_id, branch_id) VALUES(?,?)',
                   (hod, cse))
        db.execute('INSERT INTO user_department_scopes(user_id, branch_id) VALUES(?,?)',
                   (dean, cse))
    return {'cse': cse, 'ece': ece, 'hod': hod, 'dean': dean, 'asst': asst}


def _client(app, uid, role):
    client = app.test_client()
    with client.session_transaction() as session:
        session['uid'] = uid
        session['role'] = role
    return client


def _admin(app):
    with app.app_context():
        row = db.query("SELECT id FROM users WHERE role='admin' LIMIT 1", one=True)
        uid = row['id'] if row else _user('admin', 'A1', 'Admin One')
    return _client(app, uid, 'admin')


def _text(pdf):
    pdfplumber = pytest.importorskip('pdfplumber')
    with pdfplumber.open(io.BytesIO(pdf)) as doc:
        return '\n'.join(page.extract_text() or '' for page in doc.pages)


def test_pdf_with_every_column_and_a_photo_fits_a4_portrait(app, data):
    pytest.importorskip('pdfplumber')
    import pdfplumber
    from PIL import Image
    buf = io.BytesIO()
    Image.new('RGB', (200, 260), (30, 90, 160)).save(buf, 'PNG')
    with app.app_context():
        ok, message = photos.save_photo('T3', buf.getvalue(), None)
        assert ok, message
        raw = faculty_directory.build_pdf(
            faculty_directory.departments(faculty_directory.all_branches()),
            ','.join(k for k, _l, _s in faculty_directory.COLUMNS))
    with pdfplumber.open(io.BytesIO(raw)) as doc:
        page = doc.pages[0]
        assert round(page.width) == 595 and round(page.height) == 842
        assert page.images and all(i['x1'] <= page.width and i['x0'] >= 0 for i in page.images)


# --------------------------------------------------------------------------- #
def test_times_taught_counts_terms_not_sections_or_spellings(app, data):
    with app.app_context():
        depts = faculty_directory.departments(faculty_directory.all_branches())
    cse = next(d for d in depts if d['code'] == 'CSE')
    asst = next(f for f in cse['faculty'] if f['emp_code'] == 'T3')
    assert dict(asst['courses']) == {'Java Programming': 3, 'Python': 1}
    assert asst['courses'][0] == ('Java Programming', 3)             # most-taught first


def test_counts_grow_when_a_new_term_is_imported(app, data):
    with app.app_context():
        _teach(data['cse'], data['asst'], 'Python', '2026-27', 4)
        cse = faculty_directory.departments(faculty_directory.all_branches())[0]
        asst = next(f for f in cse['faculty'] if f['emp_code'] == 'T3')
        assert dict(asst['courses'])['Python'] == 2


def test_each_department_counts_only_its_own_classes(app, data):
    with app.app_context():
        depts = faculty_directory.departments(faculty_directory.all_branches())
    ece = next(d for d in depts if d['code'] == 'ECE')
    assert [(f['emp_code'], f['courses']) for f in ece['faculty']] == [('T3', [('Signals', 1)])]


def test_inactive_teachers_are_left_out_and_order_is_by_seniority(app, data):
    with app.app_context():
        cse = next(d for d in faculty_directory.departments(faculty_directory.all_branches())
                   if d['code'] == 'CSE')
    assert [f['emp_code'] for f in cse['faculty']] == ['T1', 'T2', 'T3', 'T4']
    assert 'T5' not in [f['emp_code'] for f in cse['faculty']]


@pytest.mark.parametrize('text,rank', [
    ('Assoc.Prof. & HoD', 0), ('Asst. Professor & Deputy HOD-3', 1), ('Professor', 2),
    ('Assoc. Professor', 3), ('Asst.Professor', 4), ('Asst. Professor Of Mathematics', 4),
    ('Lecturer', 5), ('', 6), (None, 6)])
def test_designation_rank(text, rank):
    assert faculty_directory.designation_rank(text) == rank


def test_format_courses():
    assert faculty_directory.format_courses([('Java', 8), ('CPP', 6)]) == 'Java(8), CPP(6)'


def test_designation_falls_back_to_the_hod_account_of_the_same_employee(app, data):
    with app.app_context():
        _user('hod', 'T4', 'No Desig HOD login', 'Professor & HoD')
        cse = next(d for d in faculty_directory.departments(faculty_directory.all_branches())
                   if d['code'] == 'CSE')
    assert next(f for f in cse['faculty'] if f['emp_code'] == 'T4')['designation'] == 'Professor & HoD'


# --------------------------------------------------------------------------- #
def test_pdf_layout_and_content(app, data):
    with app.app_context():
        pdf = faculty_directory.build_pdf(
            faculty_directory.departments(faculty_directory.all_branches()))
    assert pdf.startswith(b'%PDF')
    text = _text(pdf)
    assert 'DEPARTMENT OF COMPUTER SCIENCE AND ENGINEERING' in text
    assert 'DEPARTMENT OF ELECTRONICS AND COMMUNICATION' in text
    assert 'Faculty Details' in text and 'Name of the Faculty' in text
    assert 'Java Programming(3), Python(1)' in text
    assert 'ASST PERSON' in text and 'Ghost Course' not in text


def test_excel_has_one_sheet_per_department(app, data):
    from openpyxl import load_workbook
    with app.app_context():
        raw = faculty_directory.build_xlsx(
            faculty_directory.departments(faculty_directory.all_branches()))
    wb = load_workbook(io.BytesIO(raw))
    # the full name is 32 characters, one over Excel's sheet-name limit, so the code is used
    assert wb.sheetnames == ['CSE', 'Electronics and Communication']
    ws = wb['CSE']
    assert ws['A3'].value == 'Faculty Details'
    assert [c.value for c in ws[5]] == [
        'Sl.No', 'Name of the Faculty', 'Emp Code', 'Photo', 'Designation', 'Email',
        'Subject (listed once)', 'Total Times Taught',
        'Course Expertise (Course Taught for no.of times)', 'Subject Code',
        'Semester(s) / Academic Year(s)', 'Time Table', 'Department (taught in)',
        'Total Courses']
    first = [c.value for c in ws[6]]
    assert first[:3] == [1, 'DR HEAD', 'T1'] and first[4] == 'Assoc. Prof. & HoD'
    # prints on A4 portrait, one page wide
    assert ws.page_setup.orientation == 'portrait' and int(ws.page_setup.paperSize) == 9      # 9 = A4
    assert ws.page_setup.fitToWidth == 1 and ws.page_setup.fitToHeight == 0
    assert ws.sheet_properties.pageSetUpPr.fitToPage is True


def _rows(ws, key_col):
    return [[c.value for c in row] for row in ws.iter_rows(min_row=6) if row[key_col].value]


def test_excel_one_row_per_subject_with_teacher_cells_merged(app, data):
    from openpyxl import load_workbook
    with app.app_context():
        raw = faculty_directory.build_xlsx(
            faculty_directory.departments(faculty_directory.all_branches()))
    ws = load_workbook(io.BytesIO(raw))['CSE']
    # Asst Person teaches Java Programming (3 terms) and Python (1): two rows, one teacher block
    rows = [[c.value for c in row] for row in ws.iter_rows(min_row=8, max_row=9)]
    assert [r[8] for r in rows] == ['Java Programming(3)', 'Python(1)']
    assert [r[6] for r in rows] == ['Java Programming', 'Python']
    assert [r[7] for r in rows] == [3, 1]
    assert rows[0][1] == 'ASST PERSON' and rows[1][1] is None          # merged name cell
    assert rows[0][13] == 2 and rows[0][12] == 'CSE'
    assert 'B8:B9' in {str(m) for m in ws.merged_cells.ranges}


def test_excel_shows_codes_terms_and_timetables(app, data):
    from openpyxl import load_workbook
    with app.app_context():
        raw = faculty_directory.build_xlsx(
            faculty_directory.departments(faculty_directory.all_branches()),
            'name,subject_code,term,timetable')
    ws = load_workbook(io.BytesIO(raw))['CSE']
    assert [c.value for c in ws[5]] == ['Name of the Faculty', 'Subject Code',
                                         'Semester(s) / Academic Year(s)', 'Time Table']
    java = [c.value for c in ws[8]]
    assert java[0] == 'ASST PERSON' and java[3] == 'T1, T2'              # sections as imported
    assert java[2].count('\n') == 2 and '2023-24' in java[2] and '2025-26' in java[2]


def test_column_picker_ignores_unknown_keys_and_falls_back_to_standard():
    assert [k for k, _ in faculty_directory.pick_columns('email,bogus,name,email')] == ['email', 'name']
    assert len(faculty_directory.pick_columns('')) == len(faculty_directory.COLUMNS)
    assert len(faculty_directory.pick_columns('bogus')) == len(faculty_directory.COLUMNS)


def test_preview_matches_the_chosen_columns_and_blanks_merged_cells(app, data):
    client = _client(app, data['hod'], 'hod')
    got = client.get('/hod/faculty-directory-preview?cols=course,name').get_json()
    assert [c['key'] for c in got['columns']] == ['course', 'name']
    assert [b['name'] for b in got['branches']] == ['Computer Science and Engineering']
    rows = got['branches'][0]['rows']
    assert rows[2]['name'] == 'ASST PERSON' and rows[3]['name'] == ''     # 2nd subject row
    assert rows[2]['course'] == 'Java Programming(3)'


def test_preview_and_cols_respect_scope(app, data):
    from openpyxl import load_workbook

    hod = _client(app, data['hod'], 'hod')
    assert hod.get(f"/hod/faculty-directory-preview?branch_id={data['ece']}").status_code == 403
    assert hod.get('/dean/faculty-directory-preview').status_code == 403
    assert app.test_client().get('/hod/faculty-directory-preview').status_code == 302
    xlsx = hod.get('/hod/faculty-directory.xlsx?cols=email,name')
    assert xlsx.status_code == 200
    ws = load_workbook(io.BytesIO(xlsx.data)).active
    assert [cell.value for cell in ws[5]] == ['Email', 'Name of the Faculty']


def test_pdf_with_chosen_columns_has_them(app, data):
    pytest.importorskip('pdfplumber')
    with app.app_context():
        _user('teacher', 'T7', 'Mail Person', 'Professor')
        db.execute("UPDATE users SET email='mail.person@example.edu' WHERE emp_code='T7'")
        _teach(data['cse'], db.query("SELECT id FROM users WHERE emp_code='T7'", one=True)['id'],
               'Networks', '2025-26', 5, 'Time Table 1', code='23CSE301')
        pdf = faculty_directory.build_pdf(
            faculty_directory.departments(faculty_directory.all_branches()),
            'name,email,subject_code,timetable,department')
    text = _text(pdf)
    assert 'mail.person@example.edu' in text and '23CSE301' in text and 'Time Table 1' in text


def test_pdf_is_always_a4_portrait_and_default_is_unchanged(app, data):
    pytest.importorskip('pdfplumber')
    import pdfplumber
    with app.app_context():
        depts = faculty_directory.departments(faculty_directory.all_branches())
        six = faculty_directory.build_pdf(depts, 'name,course,emp_code,email,term,timetable')
        seven = faculty_directory.build_pdf(depts, 'name,course,emp_code,email,term,timetable,department')
        default = faculty_directory.build_pdf(depts)
    every = faculty_directory.build_pdf(depts, ','.join(k for k, _l, _s in faculty_directory.COLUMNS))
    for raw in (six, seven, every, default):
        with pdfplumber.open(io.BytesIO(raw)) as doc:
            page = doc.pages[0]
            assert round(page.width) == 595 and round(page.height) == 842      # A4 portrait
    assert 'Java Programming(3), Python(1)' in _text(default)           # original layout


def test_hod_pdf_route_accepts_cols(app, data):
    client = _client(app, data['hod'], 'hod')
    resp = client.get('/hod/faculty-directory.pdf?cols=name,email')
    assert resp.status_code == 200 and resp.data.startswith(b'%PDF')


def test_excel_text_is_never_a_formula(app, data):
    from openpyxl import load_workbook
    with app.app_context():
        _user('teacher', 'T9', '=HYPERLINK("http://x")', '=1+1')
        _teach(data['cse'], db.query("SELECT id FROM users WHERE emp_code='T9'", one=True)['id'],
               '=SUM(A1)', '2025-26', 3)
        raw = faculty_directory.build_xlsx(
            faculty_directory.departments(faculty_directory.all_branches()))
    ws = load_workbook(io.BytesIO(raw))['CSE']
    cells = [c for row in ws.iter_rows(min_row=6) for c in row if c.value]
    assert cells and all(c.data_type != 'f' for c in cells)


def test_excel_embeds_a_photo_when_there_is_one(app, data):
    from PIL import Image
    from openpyxl import load_workbook
    buf = io.BytesIO()
    Image.new('RGB', (200, 260), (30, 90, 160)).save(buf, 'PNG')
    with app.app_context():
        ok, message = photos.save_photo('T3', buf.getvalue(), None)
        assert ok, message
        raw = faculty_directory.build_xlsx(
            faculty_directory.departments(faculty_directory.all_branches()))
    ws = load_workbook(io.BytesIO(raw))['CSE']
    assert len(ws._images) == 1


# --------------------------------------------------------------------------- #
def test_hod_downloads_only_their_department(app, data):
    client = _client(app, data['hod'], 'hod')
    pdf = client.get('/hod/faculty-directory.pdf')
    assert pdf.status_code == 200 and pdf.mimetype == 'application/pdf'
    assert pdf.headers['Cache-Control'] == 'no-store'
    assert 'faculty_details_CSE.pdf' in pdf.headers['Content-Disposition']
    text = _text(pdf.data)
    assert 'COMPUTER SCIENCE' in text and 'ELECTRONICS' not in text
    xlsx = client.get('/hod/faculty-directory.xlsx')
    assert xlsx.status_code == 200 and 'spreadsheetml' in xlsx.mimetype


def test_dean_downloads_only_their_department(app, data):
    client = _client(app, data['dean'], 'dean')
    assert client.get('/dean/faculty-directory.xlsx').status_code == 200
    assert 'ELECTRONICS' not in _text(client.get('/dean/faculty-directory.pdf').data)


def test_hod_cannot_ask_for_another_department(app, data):
    client = _client(app, data['hod'], 'hod')
    assert client.get(f"/hod/faculty-directory.pdf?branch_id={data['ece']}").status_code == 403
    assert client.get('/hod/faculty-directory.pdf?branch_id=abc').status_code == 400
    assert client.get(f"/hod/faculty-directory.pdf?branch_id={data['cse']}").status_code == 200


def test_roles_cannot_use_each_others_routes(app, data):
    hod = _client(app, data['hod'], 'hod')
    assert hod.get('/dean/faculty-directory.pdf').status_code == 403
    assert hod.get('/admin/faculty-directory.pdf').status_code == 403
    assert hod.get('/admin/faculty-directory').status_code == 403
    anonymous = app.test_client()
    assert anonymous.get('/hod/faculty-directory.pdf').status_code == 302


def test_admin_page_and_downloads(app, data):
    client = _admin(app)
    page = client.get('/admin/faculty-directory').get_data(as_text=True)
    assert 'Computer Science and Engineering' in page and 'Electronics and Communication' in page
    both = _text(client.get('/admin/faculty-directory.pdf').data)
    assert 'COMPUTER SCIENCE' in both and 'ELECTRONICS' in both
    one = client.get(f"/admin/faculty-directory.pdf?branch_id={data['ece']}")
    assert 'faculty_details_ECE.pdf' in one.headers['Content-Disposition']
    assert 'COMPUTER SCIENCE' not in _text(one.data)
    assert client.get('/admin/faculty-directory.pdf?branch_id=99999').status_code == 404


def test_download_is_audited(app, data):
    _client(app, data['hod'], 'hod').get('/hod/faculty-directory.pdf')
    with app.app_context():
        row = db.query("SELECT detail FROM audit_log WHERE action='hod.faculty_directory.pdf'",
                       one=True)
    assert row and '1 department' in row['detail']


# --------------------------------------------------------------------------- #
def _photo_sheet(rows, with_designation=True):
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.append(['S.No', 'Time Table', 'Emp.Code', 'Emp.Name']
              + (['Designation'] if with_designation else []) + ['Photo'])
    for i, (code, name, desig) in enumerate(rows, 1):
        ws.append([i, 'T1', code, name] + ([desig] if with_designation else []) + [None])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def test_photo_import_saves_designation_even_without_a_picture(app, data):
    with app.app_context():
        raw = _photo_sheet([('T4', 'No Desig', ' Asst.  Professor '), ('T1', 'Dr Head', ''),
                            ('T3', 'Asst Person', 'Asst. Professor')])
        result = photos.import_photo_workbook(raw, None)
        assert [d['emp_code'] for d in result['designations']] == ['T4']
        row = db.query("SELECT designation FROM users WHERE emp_code='T4' AND role='teacher'",
                       one=True)
        assert row['designation'] == 'Asst. Professor'
        # a blank cell never clears an existing designation
        assert db.query("SELECT designation FROM users WHERE emp_code='T1'",
                        one=True)['designation'] == 'Assoc. Prof. & HoD'


def test_photo_import_leaves_hod_and_dean_designations_alone(app, data):
    with app.app_context():
        hod_login = _user('hod', 'T2', 'Prof as HOD', 'Head of Department')
        photos.import_photo_workbook(_photo_sheet([('T2', 'Dr Prof', 'Professor & Dean')]), None)
        assert db.query('SELECT designation FROM users WHERE id=?', (hod_login,),
                        one=True)['designation'] == 'Head of Department'


def test_photo_import_without_a_designation_column_still_works(app, data):
    with app.app_context():
        result = photos.import_photo_workbook(
            _photo_sheet([('T4', 'No Desig', None)], with_designation=False), None)
        assert result['problems'] == [] and result['designations'] == []
