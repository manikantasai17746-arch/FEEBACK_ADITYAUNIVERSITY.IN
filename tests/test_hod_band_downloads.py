"""HOD 'Teachers by Score Band' Excel / PDF downloads."""
import os
import tempfile
from io import BytesIO

import pytest

from feedback_system import create_app, db, reports
from feedback_system.security import hash_password
from helpers import login, login_as_blocked_teacher

PW = 'hodpass123'
TEACHER_PW = 'teacher@123'


@pytest.fixture(scope='module')
def app():
    tmpdir = tempfile.mkdtemp(prefix='ffs-hod-band-dl-')
    return create_app({
        'TESTING': True, 'DATABASE': os.path.join(tmpdir, 'test.db'),
        'DATABASE_URL': None, 'SECRET_KEY': 'test-hod-band-dl', 'AUTO_IMPORT': True,
        'ADMIN_EMAIL': 'admin@college.edu', 'ADMIN_PASSWORD': 'admin123',
        'DEFAULT_TEACHER_PASSWORD': TEACHER_PW, 'DEFAULT_STUDENT_PASSWORD': 'student@123',
        'LOGIN_MAX_ATTEMPTS': 50, 'REQUIRE_ACCOUNT_SETUP': False,
    })


@pytest.fixture()
def client(app):
    return app.test_client()


def _seed_hod(app):
    with app.app_context():
        branch = db.query("SELECT id FROM branches WHERE code='CSE'", one=True)
        if not branch:
            db.execute("INSERT INTO branches(code, name) VALUES('CSE','CSE')")
            branch = db.query("SELECT id FROM branches WHERE code='CSE'", one=True)
        if not db.query('SELECT branch_id FROM dean_hod_releases WHERE branch_id=?',
                        (branch['id'],), one=True):
            db.execute(
                'INSERT INTO dean_hod_releases(branch_id,published_at,legacy_migrated) '
                'VALUES(?,CURRENT_TIMESTAMP,0)',
                (branch['id'],))
        if not db.query("SELECT id FROM users WHERE username='HODBAND1'", one=True):
            db.execute(
                """INSERT INTO users(role, username, emp_code, name, email, password_hash,
                                     is_active, onboarding_complete)
                   VALUES('hod','HODBAND1','HODBAND1','Band HOD','hodband@test.edu',?,1,1)""",
                (hash_password(PW),))
            hod = db.query("SELECT id FROM users WHERE username='HODBAND1'", one=True)
            db.execute("INSERT INTO user_department_scopes(user_id, branch_id, is_primary) "
                       "VALUES(?,?,1)", (hod['id'], branch['id']))


def _hod(client):
    assert login(client, '/hod/login', {'emp_code': 'HODBAND1', 'password': PW}).status_code == 302
    return client


BANDS = [
    {'key': 'low', 'label': 'Below 75% (0 – 74.5%)', 'count': 2, 'rows': [
        {'form_id': 1, 'teacher_user_id': 1, 'teacher_name': 'A One', 'teacher_emp_code': 'E1', 'subject_code': 'CS1',
         'subject_name': 'Data Structures', 'category': 'main', 'valid_responses': 3,
         'overall_score': 62.5, 'teacher_email': 'a@x.edu'},
        {'form_id': 2, 'teacher_user_id': 2, 'teacher_name': 'B Two', 'teacher_emp_code': 'E2', 'subject_code': 'CS2',
         'subject_name': 'Algorithms', 'category': 'lab', 'response_count': 1,
         'overall_score': 52.08, 'teacher_email': ''}]},
    {'key': 'mid', 'label': 'Below 90% (74.6 – 89.5%)', 'count': 0, 'rows': []},
]


def test_unit_pdf_and_xlsx_builders():
    pdf = reports.build_band_list_pdf(BANDS, 'T', generated_at='now', filter_lines=['x'])
    assert pdf[:4] == b'%PDF' and len(pdf) > 500
    from openpyxl import load_workbook
    wb = load_workbook(BytesIO(reports.build_band_list_xlsx(BANDS, 'T')))
    assert wb.sheetnames == ['All bands']          # empty band gets no sheet
    ws = wb['All bands']
    # Logo banner, the department line first, the report heading on the next line, headings.
    assert ws['A1'].value.startswith('DEPARTMENT OF') and 'Applicable' not in ws['A1'].value
    assert 'Feedback Summary Report' in ws['A2'].value
    assert [c.value for c in ws[3]] == [
        'S.no', 'Staff Name', 'Employee ID', 'Subject Name', 'Section',
        'Total Eligible Students', 'Responded Students', 'Total Percentage']
    rows = [r for r in ws.iter_rows(min_row=4, values_only=True) if r[3]]
    assert [r[1] for r in rows] == ['B Two', 'A One']
    assert [r[3] for r in rows] == ['Algorithms Lab', 'Data Structures']
    assert [r[7] for r in rows] == [52.08, 62.5]                  # Total Percentage
    assert ws.max_column == 8


def test_download_routes_and_scope(app, client):
    _seed_hod(app)
    # not logged in -> blocked
    assert client.get('/hod/performance/bands/download.pdf').status_code in (302, 401, 403)
    c = _hod(client)
    for fmt, mime in (('pdf', 'application/pdf'),
                      ('xlsx', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')):
        for q in ('', '?band=low', '?band=high&category=main&semester_id=1'):
            r = c.get(f'/hod/performance/bands/download.{fmt}{q}')
            assert r.status_code == 200, (fmt, q)
            assert r.mimetype == mime
            assert 'attachment' in r.headers['Content-Disposition']
    assert c.get('/hod/performance/bands/download.csv').status_code == 404
    assert c.get('/hod/performance/bands/download.pdf?band=nope').status_code == 404


def test_teacher_cannot_download(app, client):
    _seed_hod(app)
    login_as_blocked_teacher(client, '6817')
    assert client.get('/hod/performance/bands/download.xlsx').status_code in (302, 403)


def test_buttons_and_file_use_same_rows_as_screen(app, client, monkeypatch):
    """All-band downloads keep the on-screen filters, and the file holds the screen's rows."""
    from feedback_system import hod
    _seed_hod(app)
    calls = []

    def fake_band_data(*args, **kwargs):
        calls.append(kwargs.get('category'))
        return [dict(b) for b in BANDS]
    monkeypatch.setattr(hod, '_band_data', fake_band_data)
    c = _hod(client)

    html = c.get('/hod/?category=main&semester_id=1').get_data(as_text=True)
    assert 'download.xlsx?band=all' in html
    assert 'Download this list' not in html and html.count('js-band-xlsx') == 1
    assert html.count('aria-expanded="false" data-band=') == len(BANDS)
    assert all('hidden' in panel.split('>')[0] for panel in html.split('data-band-panel=')[1:])
    assert 'category=main' in html and 'semester_id=1' in html

    page = c.get('/hod/performance/bands?category=lab').get_data(as_text=True)
    assert 'download.xlsx?band=all' in page and 'category=lab' in page
    assert 'id="band-mail-form"' not in page
    opened = c.get('/hod/performance/bands?category=lab&band=low').get_data(as_text=True)
    assert 'id="band-mail-form"' in opened and 'Download this band' not in opened

    calls.clear()
    r = c.get('/hod/performance/bands/download.xlsx?band=low&category=lab')
    assert calls == ['lab']                       # same category filter as the screen
    from openpyxl import load_workbook
    wb = load_workbook(BytesIO(r.data))
    assert wb.sheetnames == ['All bands']
    names = [row[1].value for row in wb['All bands'].iter_rows(min_row=1) if row[0].value == 1 or row[0].value == 2]
    assert names == ['B Two', 'A One']


def test_pdf_notice_is_optional_and_safe(app, client, monkeypatch):
    from feedback_system import hod
    _seed_hod(app)
    monkeypatch.setattr(hod, '_band_data', lambda *a, **k: [dict(b) for b in BANDS])
    seen = []
    real = reports.build_band_list_pdf

    def spy(*a, **k):
        seen.append(k.get('notice'))
        return real(*a, **k)
    monkeypatch.setattr(reports, 'build_band_list_pdf', spy)
    c = _hod(client)
    assert c.get('/hod/performance/bands/download.pdf?band=low').status_code == 200          # skip
    r = c.get('/hod/performance/bands/download.pdf?band=low&notice=Meet%20me%20%3Cb%3EMonday%3C%2Fb%3E%0Aplease')
    assert r.status_code == 200 and r.data[:4] == b'%PDF'
    assert c.get('/hod/performance/bands/download.pdf?band=low&notice=' + 'x' * 5000).status_code == 200
    assert c.get('/hod/performance/bands/download.xlsx?band=low&notice=hi').status_code == 200
    assert seen[0] == '' and seen[1] == 'Meet me <b>Monday</b>\nplease' and len(seen[2]) == 1000
    assert seen[3:] == []                       # Excel never gets a notice


def test_notice_box_is_added_to_pdf_unit():
    plain = reports.build_band_list_pdf(BANDS, 'T')
    noted = reports.build_band_list_pdf(BANDS, 'T', notice='Please meet HOD <script>')
    assert noted[:4] == b'%PDF' and len(noted) != len(plain)


def _pdf_text(data):
    pytest.importorskip('pypdf')
    from pypdf import PdfReader
    return '\n'.join(pg.extract_text() for pg in PdfReader(BytesIO(data)).pages)


def test_band_pdf_uses_the_pending_pdf_layout():
    pytest.importorskip('pypdf')
    pdf = reports.build_band_list_pdf(
        BANDS, 'Teachers by Score Band \u2014 All score bands', subtitle='Prepared for HOD One',
        generated_at='now',
        filter_lines=['HOD scope: MCA', 'Score band: All score bands', 'Category: All'],
        notice='Meet me <b>Monday</b>', footer='Faculty Feedback System')
    from pypdf import PdfReader
    page = PdfReader(BytesIO(pdf)).pages[0]
    assert float(page.mediabox.width) < float(page.mediabox.height)         # portrait, like the pending PDF
    assert len(page.images) == 1                                           # the university logo
    text = _pdf_text(pdf)
    for needle in ('Department', 'MCA',
                   'Total teacher cards', 'Notice to the teachers', 'Meet me <b>Monday</b>',
                   'Below 75% \u2014 2 teacher(s)', 'A One', 'a@x.edu', 'CS1', 'Data Structures',
                   '62.50', 'B Two', '52.08', 'Below 90%', 'No teachers in this score band.'):
        assert needle in text, needle
    # no Category column: Lab / Second rows say so after the subject (as in the Excel),
    # Main rows say nothing
    assert 'Category' not in text and 'Theory Faculty' not in text
    assert 'Algorithms Lab' in text.replace('\n', ' ')
    # removed from the page: the big title, "Prepared for", the HOD scope label, and the
    # Score band / Category rows; the score range in brackets is not printed either
    for gone in ('Teachers by Score Band', 'Prepared for', 'HOD One', 'HOD scope',
                 'Score band', 'Category:', '0 – 74.5%', '74.6 – 89.5%'):
        assert gone not in text, gone


def test_scope_dialog_lists_bands_and_only_the_hods_departments(app, client, monkeypatch):
    from feedback_system import hod
    _seed_hod(app)
    monkeypatch.setattr(hod, '_band_data', lambda *a, **k: [dict(b) for b in BANDS])
    assert client.get('/hod/performance/bands/scope').status_code in (302, 401, 403)
    c = _hod(client)
    got = c.get('/hod/performance/bands/scope').get_json()
    assert [b['key'] for b in got['bands']] == ['low', 'mid']
    assert [d['code'] for d in got['departments']] == ['CSE']              # only his own department
    assert set(got['departments'][0]) == {'id', 'code', 'name'} and got['selected_branch'] == 0
    assert 'teacher' not in str(got).lower()
    # a department that is not his is ignored, not echoed back as selected
    assert c.get('/hod/performance/bands/scope?branch_id=99999').get_json()['selected_branch'] == 0


def test_several_bands_can_be_downloaded_together(app, client, monkeypatch):
    from feedback_system import hod
    _seed_hod(app)
    monkeypatch.setattr(hod, '_band_data', lambda *a, **k: [dict(b) for b in BANDS])
    c = _hod(client)
    r = c.get('/hod/performance/bands/download.xlsx?band=low,mid')
    assert r.status_code == 200
    assert 'Feedback Summary Report' in r.headers['Content-Disposition']
    from openpyxl import load_workbook
    assert load_workbook(BytesIO(r.data)).sheetnames == ['All bands']
    assert c.get('/hod/performance/bands/download.pdf?band=low,nope').status_code == 200   # unknown key ignored
    assert c.get('/hod/performance/bands/download.pdf?band=nope,zzz').status_code == 404
    all_pdf = c.get('/hod/performance/bands/download.pdf?band=low,all')
    assert all_pdf.status_code == 200
    assert 'Feedback Summary Report' in all_pdf.headers['Content-Disposition']
    assert 'TLP' not in all_pdf.headers['Content-Disposition']
    # one department: its code is in the file name
    one = c.get(f"/hod/performance/bands/download.pdf?band=all&branch_id={db_branch_id(app)}")
    assert 'Feedback Summary Report' in one.headers['Content-Disposition']


def db_branch_id(app):
    with app.app_context():
        return db.query("SELECT id FROM branches WHERE code='CSE'", one=True)['id']


def test_pdf_with_chosen_columns_is_the_excel_table(app, client, monkeypatch):
    pytest.importorskip('pdfplumber')
    import pdfplumber
    from feedback_system import hod
    _seed_hod(app)
    monkeypatch.setattr(hod, '_band_data', lambda *a, **k: [dict(b) for b in BANDS])
    c = _hod(client)
    r = c.get('/hod/performance/bands/download.pdf?band=all&cols=emp,staff,subject,total,overall'
              '&notice=Meet+the+HOD')
    assert r.status_code == 200 and r.data[:4] == b'%PDF'
    with pdfplumber.open(BytesIO(r.data)) as pdf:
        text = ' '.join(page.extract_text() or '' for page in pdf.pages)
    for word in ('Staff', 'Employee', 'Overall', 'Percentage', 'A One', 'Data Structures',
                 'Meet the HOD', 'Notice to the teachers'):
        assert word in text, word
    assert text.index('Employee') < text.index('Staff')
    assert 'Email' not in text.split('Generated')[0]                      # a column that was not ticked
    # no cols -> the original card list is unchanged
    assert c.get('/hod/performance/bands/download.pdf?band=all').status_code == 200
