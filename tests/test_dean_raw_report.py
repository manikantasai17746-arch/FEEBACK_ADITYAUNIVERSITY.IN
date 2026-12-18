from io import BytesIO

from openpyxl import load_workbook

from feedback_system import db
from test_dean_teacher_reports import _dean_client
from test_teacher_report import app, data  # noqa: F401


URL = '/dean/teacher-reports/raw.xlsx'


def _book(response):
    assert response.status_code == 200
    assert response.headers['Cache-Control'] == 'no-store'
    assert 'raw_report' in response.headers['Content-Disposition']
    return load_workbook(BytesIO(response.data))


def test_raw_report_matches_filters_and_original_marks(app, data, monkeypatch):
    client = _dean_client(app, data, monkeypatch)
    page = client.get('/dean/teacher-reports').text
    assert f'formaction="{URL}"' in page and 'Raw Report (Excel)' in page
    sheet = _book(client.get(URL + '?flat=1')).active
    assert sheet.auto_filter.ref and not sheet.merged_cells.ranges
    header, *rows = list(sheet.values)
    assert len(rows) == 6
    assert {r[1] for r in rows} == {'AAA'}
    assert {r[9] for r in rows} == {'Maths', 'ColleagueSubject'}
    assert 'Good (4)' in {r[header.index('Question of main')] for r in rows}
    assert 'Good (3)' in {r[header.index('Question of lab')] for r in rows}
    assert 'Nice classes' in str(rows) and 'ROLL' not in str(rows)
    assert sheet.freeze_panes == 'B2'
    lab = _book(client.get(URL + '?filtered=1&types=lab&phases=phase1')).active
    assert lab.max_row == 3 and 'Question of main' not in str(list(lab.values))
    for query in ('filtered=1', 'phase_filtered=1', 'phases=phase2', f"branch_id={data['b']}"):
        assert client.get(URL + '?' + query).status_code == 302


def test_raw_report_grouping_and_literal_text(app, data, monkeypatch):
    client = _dean_client(app, data, monkeypatch, ('a', 'b'))
    with app.app_context():
        f = db.query("SELECT id,session_id FROM feedback_forms WHERE subject_name='ColleagueSubject'", one=True)
        rating, comment = db.query('SELECT id FROM form_questions WHERE form_id=? ORDER BY position', (f['id'],))
        opt = db.query("SELECT id FROM question_options WHERE question_id=? AND label='Good'",
                       (rating['id'],), one=True)
        for q, oid, text in [(rating, opt['id'], None), (comment, None, '=1+1')]:
            db.execute("""INSERT INTO feedback_responses
                (form_id,session_id,category,question_id,option_id,text_value,response_group,created_day,comment_stars)
                VALUES(?,?,'main',?,?,?,'private-token','2026-01-01',?)""",
                       (f['id'], f['session_id'], q['id'], oid, text, 4 if text else None))
    book = _book(client.get(URL + f"?layout=subject&branch_id={data['a']}"))
    assert len(book.sheetnames) == 3
    sheet = next(s for s in book if s['J2'].value == 'ColleagueSubject')
    assert sheet.max_row == 3
    row = next(row for row in sheet.rows if row[-2].value == '=1+1')
    assert row[-2].data_type == 's' and row[-3].value == 'Good (4)'
    assert row[-1].value == '4'
    assert 'private-token' not in str(list(sheet.values))
    assert '2026-01-01' not in str(list(sheet.values))
    assert 'OtherDeptSubject' not in str([list(s.values) for s in book])


def test_raw_report_dean_only(app, data):
    client = app.test_client()
    assert client.get(URL).status_code in (302, 401, 403)
    with client.session_transaction() as session:
        session['uid'], session['role'] = data['hod'], 'hod'
    assert client.get(URL).status_code == 403


def test_repeated_details_merge_across_phases_but_keep_answers(app, data, monkeypatch):
    client = _dean_client(app, data, monkeypatch)
    with app.app_context():
        form = db.query("SELECT id, session_id FROM feedback_forms WHERE subject_name='ColleagueSubject'", one=True)
        db.execute("UPDATE feedback_forms SET phase='phase2' WHERE id=?", (form['id'],))
        from test_teacher_report import _form, NEW
        fid = _form(data['a'], data['other'], 'main', NEW, ['Good', 'Good'], subject='ColleagueSubject')
        db.execute("UPDATE feedback_forms SET phase='phase1' WHERE id=?", (fid,))
        db.execute("UPDATE form_sessions SET session_id=? WHERE form_id=?", (form['session_id'], fid))
        db.execute("UPDATE submissions SET session_id=? WHERE form_id=?", (form['session_id'], fid))
    for query in ('', '?layout=subject'):
        book = _book(client.get(URL + query))
        sheet = next(s for s in book if any(c.value == 'ColleagueSubject' for c in s['J']))
        first = next(c.row for c in sheet['J'] if c.value == 'ColleagueSubject')
        ranges = {str(r) for r in sheet.merged_cells.ranges}
        for col in 'BCDEGHIJK':
            assert f'{col}{first}:{col}{first+2}' in ranges
        assert f'F{first}:F{first+1}' in ranges
        assert sheet.cell(first, 6).value == 'Phase 1'
        assert sheet.cell(first+2, 6).value == 'Phase 2'
        q = next(c.column for c in sheet[1] if c.value == 'Question of main')
        assert [sheet.cell(i, q).value for i in range(first, first+3)] == ['Good (4)', 'Good (4)', 'Poor (1)']
        assert [sheet.cell(i, 1).value for i in range(first, first+3)] == list(range(first-1, first+2))
