"""The admin teacher directory uses the authenticated photo route."""
from io import BytesIO
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.drawing.image import Image

from feedback_system import db, photos
from test_photo_import_no_limit import _admin, _app


def test_teacher_photo_and_initials():
    app = _app()
    client = _admin(app)
    with app.app_context():
        for code, name in [('FAC001', 'Test Faculty'), ('FAC002', 'Example Person')]:
            db.execute("INSERT INTO users(role, username, emp_code, name, password_hash) "
                       "VALUES('teacher',?,?,?,'x')", (code, code, name))
        data = (Path(app.static_folder) / 'img/favicon-emblem.png').read_bytes()
        assert photos.save_photo('FAC001', data, None)[0]
    page = client.get('/admin/teachers').text
    assert 'href="/employee-photo/FAC001"' in page
    assert 'loading="lazy"' in page and 'id="teacher-viewer"' in page
    assert '/employee-photo/FAC002' not in page and '>EP</span>' in page
    assert client.get('/employee-photo/FAC001').mimetype.startswith('image/')
    manage = client.get('/photos/manage/FAC001?next=/admin/photos').text
    assert 'Skip for now' not in manage
    assert 'Update photo' in manage and 'Save photo' not in manage
    assert 'href="/admin/teachers"' in manage and 'Back to teachers' in manage
    assert 'View in teacher emails' not in manage and 'Remove photo' not in manage
    assert 'name="next" value="/admin/photos"' in manage
    filtered = client.get('/admin/teachers?q=FAC002').text
    assert 'Example Person' in filtered and 'Test Faculty' not in filtered


def test_missing_teacher_details_filters():
    app = _app()
    client = _admin(app)
    with app.app_context():
        image = (Path(app.static_folder) / 'img/favicon-emblem.png').read_bytes()
        for code, email, photo in [('E01', None, True), ('P02', 'staff@college.edu', False),
                                   ('B03', '', False), ('C04', 'valid@college.edu', True),
                                   ('T05', 'staff@example.com', True), ('I06', 'invalid', True)]:
            db.execute("INSERT INTO users(role, username, emp_code, name, password_hash, email) "
                       "VALUES('teacher',?,?,?,'x',?)", (code, code, code, email))
            if photo:
                assert photos.save_photo(code, image, None)[0]
    assert 'Missing email or photo' in client.get('/admin/teachers').text

    def matches(query):
        page = client.get('/admin/teachers?missing=' + query)
        assert page.status_code == 200
        return {code for code in ('E01', 'P02', 'B03', 'C04', 'T05', 'I06')
                if f'Employee code {code}<' in page.text}

    assert matches('any') == {'E01', 'P02', 'B03', 'T05', 'I06'}
    assert matches('email') == {'E01', 'B03', 'T05', 'I06'}
    assert matches('photo') == {'P02', 'B03'}
    assert matches('both') == {'B03'}
    assert matches('photo&q=P02') == {'P02'}
    assert matches('any&branch_id=-1') == set()
    assert client.get('/admin/teachers?missing=unknown').status_code == 400


def test_filtered_template_round_trip():
    app = _app()
    client = _admin(app)
    url = '/admin/teachers/missing.xlsx'
    assert app.test_client().get(url + '?missing=any').status_code in (302, 403)
    assert client.get(url).status_code == 400
    assert client.get(url + '?missing=bad').status_code == 400
    with app.app_context():
        image = (Path(app.static_folder) / 'img/favicon-emblem.png').read_bytes()
        for code, name, email in [('001', '=One', 'test@example.com'), ('002', 'Two', 'two@college.edu'),
                                  ('003', 'Three', None), ('004', 'Four', 'four@college.edu')]:
            db.execute("INSERT INTO users(role, username, emp_code, name, password_hash, email) "
                       "VALUES('teacher',?,?,?,'x',?)", (code, code, name, email))
        db.execute("UPDATE users SET designation='Professor' WHERE emp_code='002'")
        for code in ('001', '004'):
            assert photos.save_photo(code, image, None)[0]

    def download(query):
        response = client.get(url + '?missing=' + query)
        assert response.status_code == 200 and 'no-store' in response.headers['Cache-Control']
        return load_workbook(BytesIO(response.data))

    page = client.get('/admin/teachers?missing=photo&q=002').text
    assert 'missing.xlsx?missing=photo&amp;q=002' in page
    assert '/admin/teachers/import?mode=update' in page
    assert 'Download Excel template' not in client.get('/admin/teachers').text
    for query, expected in [('photo&q=002', {'002'}), ('email', {'001', '003'}),
                            ('both', {'003'}), ('any&branch_id=-1', set())]:
        assert {c.value for c in download(query).active['B'][1:]} == expected
    book = download('any')
    sheet = book.active
    assert tuple(sheet.values)[0] == ('S.No', 'Emp.Code', 'Emp.Name', 'Photo (optional)', 'Designation', 'Email')
    assert all(c.fill.fgColor.rgb.endswith('04529B') and c.font.bold for c in sheet[1])
    assert sheet.sheet_format.defaultRowHeight == 15
    codes = {c.value: c.row for c in sheet['B'][1:]}
    assert set(codes) == {'001', '002', '003'}
    assert sheet.cell(codes['001'], 3).data_type == 's'
    assert sheet.cell(codes['001'], 4).value is None
    assert len(sheet._images) == 1
    anchor = sheet._images[0].anchor._from
    assert (anchor.col, anchor.row) == (3, codes['001'] - 1)
    assert sheet.row_dimensions[codes['001']].height == 72
    assert sheet.row_dimensions[codes['002']].height is None
    assert sheet.cell(codes['002'], 5).value == 'Professor'
    assert sheet.cell(codes['002'], 6).value == 'two@college.edu'
    for code, col in [('001', 6), ('002', 4), ('003', 4), ('003', 6)]:
        cell = sheet.cell(codes[code], col)
        assert cell.value is None and cell.fill.patternType is None
    sheet.cell(codes['001'], 6).value = 'one@college.edu'
    sheet.add_image(Image(BytesIO(image)), f"D{codes['002']}")
    output = BytesIO()
    book.save(output)
    with app.app_context():
        entries, _, problems = photos.read_photo_workbook(output.getvalue())
        assert not problems
        assert {e['emp_code']: e['data'] for e in entries}['001'] == photos.get_photo('001')['data']
        result = photos.import_photo_workbook(output.getvalue(), None, overwrite=False)
        assert not result['problems'] and photos.has_any_photo('002')
        assert db.query("SELECT email FROM users WHERE emp_code='001'", one=True)['email'] == 'one@college.edu'


def test_exact_employee_code_is_listed_first():
    app = _app()
    client = _admin(app)
    with app.app_context():
        for code, name in [('5910', 'Aaa Teacher'), ('14', 'Bbb Teacher'), ('1', 'Zzz Teacher')]:
            db.execute("INSERT INTO users(role, username, emp_code, name, password_hash) "
                       "VALUES('teacher',?,?,?,'x')", (code, code, name))
    page = client.get('/admin/teachers?q=1').text
    assert page.index('Zzz Teacher') < page.index('Bbb Teacher') < page.index('Aaa Teacher')
