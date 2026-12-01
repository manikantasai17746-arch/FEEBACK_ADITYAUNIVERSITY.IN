"""Excel summary report for the HOD and the Dean: one sheet per department."""
import io

import pytest
from openpyxl import load_workbook

from feedback_system import db, summary_excel
from test_teacher_report import (NEW, OLD, _form, _insert, _user, app, data)  # noqa: F401

KEY = '|1|phase1'      # academic year (none in the test data) | semester 1 | phase 1


def _client(app, uid, role, branches, monkeypatch):
    monkeypatch.setattr(summary_excel, 'scoped_branches', lambda user: branches)
    client = app.test_client()
    with client.session_transaction() as session:
        session['uid'], session['role'] = uid, role
    return client


def _hod(app, data, monkeypatch):
    return _client(app, data['hod'], 'hod',
                   [{'id': data['a'], 'code': 'AAA', 'name': 'A'}], monkeypatch)


def _dean(app, data, monkeypatch):
    with app.app_context():
        dean = _user('dean', 'D1')
    return _client(app, dean, 'dean',
                   [{'id': data['a'], 'code': 'AAA', 'name': 'A'},
                    {'id': data['b'], 'code': 'BBB', 'name': 'B'}], monkeypatch)


def _book(response):
    assert response.status_code == 200
    assert response.mimetype == summary_excel._XLSX
    return load_workbook(io.BytesIO(response.data))


def test_rows_match_the_report_numbers_and_skip_open_forms(app, data):
    with app.app_context():
        reports = summary_excel.available_reports([data['a'], data['b']])
        assert [r['key'] for r in reports] == [KEY]
        assert reports[0]['label'] == 'I Sem · Phase-I'
        rows = summary_excel.summary_rows([data['a']], reports[0])[data['a']]
    by = {(r['emp_code'], r['subject']): r for r in rows}
    maths = [r for r in rows if r['subject'] == 'Maths' and r['emp_code'] == 'E100']
    assert sorted(r['responded'] for r in maths) == [2, 3]
    assert sorted(r['percent'] for r in maths) == pytest.approx([62.5, 73.33])
    assert by[('E100', 'Empty subject')]['percent'] is None
    assert by[('E100', 'Empty subject')]['responded'] == 0
    assert ('E200', 'ColleagueSubject') in by
    assert not any(r['subject'] in ('OpenSubject', 'OtherDeptSubject') for r in rows)
    assert [r['teacher'] for r in rows] == sorted(r['teacher'] for r in rows)


def test_hod_downloads_a_sheet_laid_out_like_the_college_summary(app, data, monkeypatch):
    client = _hod(app, data, monkeypatch)
    book = _book(client.get('/hod/summary-excel.xlsx?report=' + KEY))
    assert book.sheetnames == ['AAA']
    ws = book['AAA']
    assert 'Applicable for Students of Aditya Engineering College (A)' in ws['A1'].value
    assert ws['A2'].value.startswith('DEPARTMENT OF  AAA\n')
    assert 'I Sem Phase-I Feedback Summary Report' in ws['A2'].value
    assert [c.value for c in ws[3]] == [
        'S.no', 'Staff Name', 'Employee ID', 'Subject Name', 'Semester', 'Branch-Section',
        'Total Eligible Students', 'Responded Students', 'Total Percentage',
        'Overall Percentage']
    assert ws['B4'].value == 'Name E100' and ws['A4'].value == 1 and ws['C4'].value == 'E100'
    assert 'A4:A6' in {str(m) for m in ws.merged_cells.ranges}     # 3 subjects, one teacher
    assert ws['A7'].value == 2 and ws['B7'].value == 'Name E200'
    assert ws['E4'].value == 'I' and ws['F4'].value.startswith('AAA - BCA-T')
    # Overall: mean of the teacher's scored rows (73.33 and 62.5; the no-response row is left out).
    assert ws['J4'].value == pytest.approx(67.92) and 'J4:J6' in {str(m) for m in ws.merged_cells.ranges}
    assert ws['J7'].value == pytest.approx(20.0)
    assert ws.freeze_panes == 'A4'
    text = '\n'.join(str(c.value) for row in ws.iter_rows() for c in row if c.value)
    for unwanted in ('ROLL', 'OpenSubject', 'OtherDeptSubject'):
        assert unwanted not in text


def test_feedback_type_ticks_are_respected(app, data, monkeypatch):
    client = _hod(app, data, monkeypatch)
    ws = _book(client.get('/hod/summary-excel.xlsx?report=' + KEY + '&types=lab'))['AAA']
    rows = [r for r in ws.iter_rows(min_row=4, values_only=True) if r[3]]
    assert [(r[3], r[7]) for r in rows] == [('Maths', 2)]
    assert rows[0][8] == pytest.approx(62.5) and rows[0][9] == pytest.approx(62.5)


def test_dean_gets_one_sheet_per_department_or_just_the_picked_one(app, data, monkeypatch):
    client = _dean(app, data, monkeypatch)
    both = _book(client.get('/dean/summary-excel.xlsx?report=' + KEY))
    assert both.sheetnames == ['AAA', 'BBB']
    assert 'OtherDeptSubject' in [c.value for c in both['BBB']['D']]
    only_b = _book(client.get(f"/dean/summary-excel.xlsx?report={KEY}&branch_id={data['b']}"))
    assert only_b.sheetnames == ['BBB']
    stray = _book(client.get(f'/dean/summary-excel.xlsx?report={KEY}&branch_id=99999'))
    assert stray.sheetnames == ['AAA', 'BBB']       # an id outside the scope is ignored


def test_bad_choices_and_other_roles_are_turned_away(app, data, monkeypatch):
    hod_client = _hod(app, data, monkeypatch)
    for query in ('', '?report=nope', '?report=' + KEY + '&types=second'):
        r = hod_client.get('/hod/summary-excel.xlsx' + query)
        assert r.status_code == 302 and r.headers['Location'].endswith('/hod/summary-excel')
    assert hod_client.get('/dean/summary-excel.xlsx?report=' + KEY).status_code == 403
    assert app.test_client().get('/hod/summary-excel.xlsx?report=' + KEY).status_code == 302
    assert app.test_client().get('/dean/summary-excel').status_code == 302


def test_pages_render_and_are_linked(app, data, monkeypatch):
    page = _hod(app, data, monkeypatch).get('/hod/summary-excel').get_data(as_text=True)
    assert 'I Sem · Phase-I' in page and 'Download Excel summary' in page
    assert 'summary-excel.xlsx' in page
    dean_page = _dean(app, data, monkeypatch).get('/dean/summary-excel').get_data(as_text=True)
    assert 'All departments' in dean_page and 'AAA' in dean_page and 'BBB' in dean_page
    hod_reports = _hod(app, data, monkeypatch).get('/hod/teacher-reports').get_data(as_text=True)
    assert '/hod/summary-excel' in hod_reports


def test_eligible_students_come_from_the_class_list_and_never_fall_below_responded(
        app, data):
    with app.app_context():
        maths = db.query(
            """SELECT f.id AS fid, fs.session_id AS sid FROM feedback_forms f
               JOIN form_sessions fs ON fs.form_id=f.id
               WHERE f.subject_name='Maths' AND f.category='main' AND f.branch_id=?""",
            (data['a'],), one=True)
        answered = [r['student_user_id'] for r in db.query(
            'SELECT student_user_id FROM submissions WHERE form_id=?', (maths['fid'],))]
        extra = [_user('student', f'EXTRA{i}') for i in range(2)]
        for sid in answered + extra:            # 3 answered + 2 who did not = 5 enrolled
            db.execute('INSERT INTO session_students(session_id, student_user_id) '
                       'VALUES(?,?)', (maths['sid'], sid))
        report = summary_excel.available_reports([data['a']])[0]
        rows = summary_excel.summary_rows([data['a']], report)[data['a']]
    main = next(r for r in rows if r['subject'] == 'Maths' and r['responded'] == 3)
    assert (main['eligible'], main['responded']) == (5, 3)
    lab = next(r for r in rows if r['subject'] == 'Maths' and r['responded'] == 2)
    assert lab['eligible'] == 2                  # no class list: never below responded


def test_overall_is_a_dash_when_none_of_the_teachers_rows_has_responses():
    rows = [{'teacher_id': 1, 'teacher': 'T One', 'emp_code': '11', 'subject': 'S',
             'semester': 'I', 'section': 'AAA - T1', 'eligible': 4, 'responded': 0,
             'percent': None}]
    book = load_workbook(io.BytesIO(summary_excel.build_workbook(
        [('AAA', 'A', rows)], {'ay': '', 'semester': 1, 'phase': 'phase1'})))
    ws = book['AAA']
    assert ws['I4'].value == '-' and ws['J4'].value == '-'


def test_only_the_chosen_columns_are_downloaded_in_sheet_order(app, data, monkeypatch):
    client = _hod(app, data, monkeypatch)
    url = '/hod/summary-excel.xlsx?report=' + KEY
    ws = _book(client.get(url + '&cols=percent&cols=name&cols=subject&cols=bogus'))['AAA']
    assert [c.value for c in ws[3]] == ['Staff Name', 'Subject Name', 'Total Percentage']
    assert ws['A4'].value == 'Name E100' and 'A4:A6' in {str(m) for m in ws.merged_cells.ranges}
    assert ws.max_column == 3

    # Teacher-level columns only: one row per teacher.
    ws = _book(client.get(url + '&cols=name&cols=overall'))['AAA']
    rows = list(ws.iter_rows(min_row=4, values_only=True))
    assert [r[0] for r in rows] == ['Name E100', 'Name E200']
    assert [r[1] for r in rows] == pytest.approx([67.92, 20.0])

    # A single column must not produce one-cell merges.
    ws = _book(client.get(url + '&cols=emp_code'))['AAA']
    assert ws.max_column == 1 and not ws.merged_cells.ranges

    # Nothing valid chosen: the standard ten.
    ws = _book(client.get(url + '&cols=bogus'))['AAA']
    assert ws.max_column == 10
    page = client.get('/hod/summary-excel').get_data(as_text=True)
    assert 'name="cols" value="overall"' in page and 'summary_columns.js' in page


def test_optional_columns_follow_the_standard_ones(app, data, monkeypatch):
    client = _hod(app, data, monkeypatch)
    url = '/hod/summary-excel.xlsx?report=' + KEY + '&types=lab'
    keys = [c[0] for c in summary_excel._ALL_COLUMNS]
    ws = _book(client.get(url + ''.join(f'&cols={k}' for k in keys)))['AAA']
    row = dict(zip([c.value for c in ws[3]], [c.value for c in ws[4]]))
    assert [c.value for c in ws[3]][:18] == [c[1] for c in summary_excel._ALL_COLUMNS][:18]
    assert row['Not Responded Students'] == 0 and row['Response Rate %'] == 100
    assert row['Feedback Type'] == 'Lab Faculty Feedback'
    assert row['Subject Code'] == '-' and row['Academic Year'] == '-'
    assert row['Department'] == 'AAA' and row['Phase'] == 'Phase-I'
    assert row['Performance Band'].startswith('Below 75%')       # 62.5
    assert row['Question of lab'] == pytest.approx(62.5)
    assert ws.max_column == 19

    ws = _book(client.get('/hod/summary-excel.xlsx?report=' + KEY + '&cols=questions'))['AAA']
    headings = [c.value for c in ws[3]]
    assert 'Question of lab' in headings and 'Question of main' in headings
    assert '-' in [c.value for c in ws['A'][3:]]      # a form without that question

    page = client.get('/hod/summary-excel').get_data(as_text=True)
    assert 'value="band" >' in page and 'value="sno" checked>' in page
