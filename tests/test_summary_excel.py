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
    assert [r['responded'] for r in maths] == [3]
    assert [r['percent'] for r in maths] == pytest.approx([73.33])
    lab = [r for r in rows if r['subject'] == 'Maths Lab' and r['emp_code'] == 'E100']
    assert [r['responded'] for r in lab] == [2]
    assert [r['percent'] for r in lab] == pytest.approx([62.5])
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
    assert ws['A1'].value is None                    # logo row only: no 'Applicable for ...' line
    assert 'Applicable' not in ws['A2'].value
    assert ws.page_setup.orientation == 'portrait' and str(ws.page_setup.paperSize) == ws.PAPERSIZE_A4
    assert ws['A2'].value.startswith('DEPARTMENT OF  AAA\n')
    assert 'I Sem Phase-I Feedback Summary Report' in ws['A2'].value
    assert [c.value for c in ws[3]] == [
        'S.no', 'Staff Name', 'Employee ID', 'Subject Name', 'Section',
        'Total Eligible Students', 'Responded Students', 'Phase-I %']
    assert ws['B4'].value == 'Name E100' and ws['A4'].value == 1 and ws['C4'].value == 'E100'
    assert 'A4:A6' in {str(m) for m in ws.merged_cells.ranges}     # 3 subjects, one teacher
    assert ws['A7'].value == 2 and ws['B7'].value == 'Name E200'
    assert 'BCA-T' in ws['E4'].value
    assert ws.freeze_panes == 'A4'
    text = '\n'.join(str(c.value) for row in ws.iter_rows() for c in row if c.value)
    for unwanted in ('ROLL', 'OpenSubject', 'OtherDeptSubject'):
        assert unwanted not in text
    ws = _book(client.get('/hod/summary-excel.xlsx?report=' + KEY + '&cols=name&cols=overall&cols=subject'))['AAA']
    # Overall: mean of the teacher's scored rows (73.33 and 62.5; the no-response row is left out).
    assert ws['B4'].value == pytest.approx(67.92) and 'B4:B6' in {str(m) for m in ws.merged_cells.ranges}
    assert ws['B7'].value == pytest.approx(20.0)


def test_feedback_type_ticks_are_respected(app, data, monkeypatch):
    client = _hod(app, data, monkeypatch)
    ws = _book(client.get('/hod/summary-excel.xlsx?report=' + KEY + '&types=lab'))['AAA']
    rows = [r for r in ws.iter_rows(min_row=4, values_only=True) if r[3]]
    assert [(r[3], r[6]) for r in rows] == [('Maths Lab', 2)]
    assert rows[0][7] == pytest.approx(62.5)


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
    assert 'I Sem · Phase-I' in page and 'Download summary' in page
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
    lab = next(r for r in rows if r['subject'] == 'Maths Lab' and r['responded'] == 2)
    assert lab['eligible'] == 2                  # no class list: never below responded


def test_overall_is_a_dash_when_none_of_the_teachers_rows_has_responses():
    rows = [{'teacher_id': 1, 'teacher': 'T One', 'emp_code': '11', 'subject': 'S',
             'semester': 'I', 'section': 'AAA - T1', 'eligible': 4, 'responded': 0,
             'percent': None}]
    book = load_workbook(io.BytesIO(summary_excel.build_workbook(
        [('AAA', 'A', rows)], {'ay': '', 'semester': 1, 'phase': 'phase1'}, columns=['percent', 'overall'])))
    ws = book['AAA']
    assert ws['A4'].value == '-' and ws['B4'].value == '-'


def test_only_the_chosen_columns_are_downloaded_in_request_order(app, data, monkeypatch):
    client = _hod(app, data, monkeypatch)
    url = '/hod/summary-excel.xlsx?report=' + KEY
    ws = _book(client.get(url + '&cols=percent&cols=name&cols=subject&cols=bogus'))['AAA']
    assert [c.value for c in ws[3]] == ['Phase-I %', 'Staff Name', 'Subject Name']
    assert ws['B4'].value == 'Name E100' and 'B4:B6' in {str(m) for m in ws.merged_cells.ranges}
    assert ws.max_column == 3

    # Teacher-level columns only: one row per teacher.
    ws = _book(client.get(url + '&cols=name&cols=overall'))['AAA']
    rows = list(ws.iter_rows(min_row=4, values_only=True))
    assert [r[0] for r in rows] == ['Name E100', 'Name E200']
    assert [r[1] for r in rows] == pytest.approx([67.92, 20.0])

    # A single column must not produce one-cell merges.
    ws = _book(client.get(url + '&cols=emp_code'))['AAA']
    assert ws.max_column == 1 and not ws.merged_cells.ranges

    # Nothing valid chosen: the standard nine (no Semester or Phase).
    ws = _book(client.get(url + '&cols=bogus'))['AAA']
    assert ws.max_column == 8
    page = client.get('/hod/summary-excel').get_data(as_text=True)
    assert 'name="cols" value="overall"' in page and 'summary_columns.js' in page


def test_optional_columns_follow_the_standard_ones(app, data, monkeypatch):
    client = _hod(app, data, monkeypatch)
    url = '/hod/summary-excel.xlsx?report=' + KEY + '&types=lab'
    keys = [c[0] for c in summary_excel._ALL_COLUMNS]
    ws = _book(client.get(url + ''.join(f'&cols={k}' for k in keys)))['AAA']
    row = dict(zip([c.value for c in ws[3]], [c.value for c in ws[4]]))
    assert [c.value for c in ws[3]][:18] == [c[1].replace('Total Percentage', 'Phase-I %')
                                              for c in summary_excel._ALL_COLUMNS][:18]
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


# --------------------------------------------------------------------------- #
# Phase-I & II report: Phase-I %, Phase-II %, Subject Overall
# --------------------------------------------------------------------------- #
def _row(teacher_id, subject, section, percent, eligible=53, responded=18, kind='Main'):
    return {'teacher_id': teacher_id, 'teacher': f'T{teacher_id}', 'emp_code': str(6000 + teacher_id),
            'subject': subject, 'semester': 'I', 'section': section, 'eligible': eligible,
            'responded': responded, 'percent': percent, 'type': kind, 'subject_code': '',
            'questions': []}


def test_mean_of_two_phases_rounds_half_up():
    assert summary_excel._mean2((83.71, 85.0)) == 84.36
    assert summary_excel._mean2((86.67, 88.0)) == 87.34
    assert summary_excel._mean2((90.0, None)) == 90.0       # one phase: that phase alone
    assert summary_excel._mean2((None, None)) is None


def test_phase_i_and_ii_report_is_offered_only_when_both_phases_have_closed_forms(monkeypatch):
    def fake(found):
        monkeypatch.setattr(summary_excel.db, 'query', lambda *a, **k: [
            {'ay': '2026-27', 'semester': 1, 'phase': ph} for ph in found])
        return [(r['key'], r['label']) for r in summary_excel.available_reports([1])]

    assert fake(['phase1']) == [('2026-27|1|phase1', 'I Sem · Phase-I · 2026-27')]
    both = fake(['phase2', 'phase1'])
    assert both == [('2026-27|1|phase1', 'I Sem · Phase-I · 2026-27'),
                    ('2026-27|1|phase2', 'I Sem · Phase-II · 2026-27'),
                    ('2026-27|1|both', 'I Sem · Phase-I & II · 2026-27')]


def test_combined_rows_pair_the_phases_and_average_them(monkeypatch):
    by_phase = {
        'phase1': {7: [_row(1, 'CODING PRACTICE Lab', 'BCA - T1', 83.71),
                       _row(1, 'DBMS Lab', 'BCA - T1', 86.67),
                       _row(2, 'Only in one', 'BCA - T1', 70.0, eligible=40, responded=9)]},
        'phase2': {7: [_row(1, 'CODING PRACTICE Lab', 'BCA - T1', 85.0, responded=20),
                       _row(1, 'DBMS Lab', 'BCA - T1', 88.0),
                       _row(3, 'Late starter', 'BCA - T2', 60.0, responded=5),
                       _row(2, 'Only in one', 'BCA - T1', None, eligible=45, responded=0)]}}
    monkeypatch.setattr(
        summary_excel, 'summary_rows',
        lambda ids, rep, cats=(), with_questions=False: (
            by_phase[rep['phase']] if rep['phase'] in by_phase else
            summary_excel._combined_rows(ids, rep, cats)))
    report = {'ay': '2026-27', 'semester': 1, 'phase': 'both'}
    rows = summary_excel._combined_rows([7], report, ('main',))[7]
    got = {r['subject']: (r['p1'], r['p2'], r['percent'], r['eligible'], r['responded'])
           for r in rows}
    assert got['CODING PRACTICE Lab'] == (83.71, 85.0, 84.36, 53, 18)
    assert got['DBMS Lab'] == (86.67, 88.0, 87.34, 53, 18)
    assert got['Only in one'] == (70.0, None, 70.0, 45, 9)    # no Phase-II answers: Phase-I alone
    assert got['Late starter'] == (None, 60.0, 60.0, 53, 5)
    assert [r['teacher_id'] for r in rows] == sorted(r['teacher_id'] for r in rows)


def test_workbook_for_the_combined_report_has_the_three_new_columns():
    rows = [dict(_row(1, 'CODING PRACTICE Lab', 'BCA - T1', 84.36), p1=83.71, p2=85.0),
            dict(_row(1, 'DBMS Lab', 'BCA - T1', 87.34), p1=86.67, p2=88.0),
            dict(_row(2, 'Late starter', 'BCA - T2', 60.0), p1=None, p2=60.0)]
    report = {'ay': '2026-27', 'semester': 1, 'phase': 'both'}
    columns = [c[0] for c in summary_excel.pick_columns(None, both=True)] + ['overall']
    book = load_workbook(io.BytesIO(summary_excel.build_workbook(
        [('BCA', 'BCA', rows)], report, columns=columns)))
    ws = book['BCA']
    assert 'I Sem Phase-I & II Feedback Summary Report(2026-27)' in ws['A2'].value
    assert [c.value for c in ws[3]] == [
        'S.no', 'Staff Name', 'Employee ID', 'Subject Name', 'Section',
        'Total Eligible Students', 'Responded Students', 'Phase-I %', 'Phase-II %',
        'Subject Overall', 'Overall Percentage']
    assert 'Phase' not in [c.value for c in ws[3]]      # Semester and Phase are optional now
    assert [ws.cell(4, c).value for c in (8, 9, 10, 11)] == [83.71, 85.0, 84.36, 85.85]
    assert [ws.cell(5, c).value for c in (8, 9, 10)] == [86.67, 88.0, 87.34]
    assert 'K4:K5' in {str(m) for m in ws.merged_cells.ranges}      # merged over the teacher
    assert [ws.cell(6, c).value for c in (8, 9, 10, 11)] == ['-', 60.0, 60.0, 60.0]


def test_other_reports_keep_the_single_total_percentage_column():
    rows = [_row(1, 'Maths', 'AAA - T1', 70.0)]
    report = {'ay': '', 'semester': 1, 'phase': 'phase2'}
    ws = load_workbook(io.BytesIO(summary_excel.build_workbook(
        [('AAA', 'A', rows)], report)))['AAA']
    assert [c.value for c in ws[3]][7:] == ['Phase-II %']   # one phase: it names the phase


# --------------------------------------------------------------------------- #
# Column picker of the Phase-I & II report
# --------------------------------------------------------------------------- #
_BOTH_REPORT = {'ay': '2026-27', 'semester': 1, 'phase': 'both'}


def _both_rows():
    return [dict(_row(1, 'CODING PRACTICE Lab', 'BCA - T1', 84.36), p1=83.71, p2=85.0)]


def _headings(cols):
    ws = load_workbook(io.BytesIO(summary_excel.build_workbook(
        [('BCA', 'BCA', _both_rows())], _BOTH_REPORT, cols)))['BCA']
    return [c.value for c in ws[3]]


def test_pick_columns_offers_the_phase_columns_only_for_the_combined_report():
    both = [c[0] for c in summary_excel.pick_columns(['percent', 'sno', 'phase1'], both=True)]
    assert both == ['phase1', 'phase2', 'subject_overall', 'sno']     # percent is not offered
    plain = [c[0] for c in summary_excel.pick_columns(['phase1', 'subject_overall', 'percent'])]
    assert plain == ['percent']                                       # no data: never picked
    assert [c[0] for c in summary_excel.pick_columns(None, both=True)] == [
        'sno', 'name', 'emp_code', 'subject', 'section', 'eligible',
        'responded', 'phase1', 'phase2', 'subject_overall']
    assert [c[0] for c in summary_excel.pick_columns(['nope'])] == [
        c[0] for c in summary_excel._COLUMNS]


def test_combined_report_lets_each_phase_column_be_hidden():
    assert _headings(['sno', 'name', 'phase1', 'subject_overall']) == [
        'S.no', 'Staff Name', 'Phase-I %', 'Subject Overall']
    assert _headings(['sno', 'name', 'subject_overall', 'overall']) == [
        'S.no', 'Staff Name', 'Subject Overall', 'Overall Percentage']


def test_combined_report_still_expands_an_old_percent_request():
    assert _headings(['sno', 'percent']) == [
        'S.no', 'Phase-I %', 'Phase-II %', 'Subject Overall']


def test_picker_marks_which_report_each_percentage_box_belongs_to(monkeypatch):
    shown = {}
    monkeypatch.setattr(summary_excel, '_context', lambda role: ([{'id': 1}], 1, [], [
        {'key': '2026-27|1|both', 'label': 'x'}]))
    monkeypatch.setattr(summary_excel, 'render_template',
                        lambda name, **ctx: shown.update(ctx) or '')
    with summary_excel.bp.root_path and __import__('flask').Flask(__name__).test_request_context('/'):
        monkeypatch.setattr(summary_excel, 'url_for', lambda *a, **k: '/x')
        summary_excel._page('hod', '/back')
    only = {key: o for key, _label, o in shown['columns']}
    assert [k for k, _l, _o in shown['columns']].index('phase1') == (
        [k for k, _l, _o in shown['columns']].index('percent') + 1)
    assert only['percent'] == 'single'
    assert only['phase1'] == only['phase2'] == only['subject_overall'] == 'both'
    assert only['sno'] == ''
    assert 'overall' not in shown['default_columns']
    assert {'percent', 'phase1', 'phase2', 'subject_overall'} <= set(shown['default_columns'])


@pytest.mark.parametrize('role,make', [('hod', _hod), ('dean', _dean)])
def test_preview_and_pdf_follow_the_chosen_order(app, data, monkeypatch, role, make):
    client = make(app, data, monkeypatch)
    query = '?report=' + KEY + '&cols=percent&cols=name'
    preview = client.get(f'/{role}/summary-excel.json' + query).get_json()
    # The preview now draws the sheet: row 0 is the title, row 1 the heading row.
    heading_row = preview['rows'][1]['cells']
    assert [c['v'] for c in heading_row if not c['skip']] == ['Phase-I %', 'Staff Name']
    assert len(preview['rows']) > 2 and preview['total'] >= preview['shown'] > 0
    pdf = client.get(f'/{role}/summary-excel.pdf' + query)
    assert pdf.status_code == 200 and pdf.mimetype == 'application/pdf'
    assert pdf.data.startswith(b'%PDF')


def _archive_colleague_subject(monkeypatch):
    """Treat the forms of one subject as belonging to an archived term."""
    monkeypatch.setattr(summary_excel.lifecycle, 'archived_form_clause',
                        lambda alias='f': f"({alias}.subject_name='ColleagueSubject')")


def test_archived_and_current_summaries_are_kept_apart(app, data, monkeypatch):
    _archive_colleague_subject(monkeypatch)
    ids = [data['a']]
    with app.app_context():
        cur = summary_excel.available_reports(ids)[0]
        arc = summary_excel.available_reports(ids, archived=True)[0]
        current = summary_excel.summary_rows(ids, cur)[data['a']]
        archived = summary_excel.summary_rows(ids, arc, archived=True)[data['a']]
    assert {r['subject'] for r in archived} == {'ColleagueSubject'}
    assert 'ColleagueSubject' not in {r['subject'] for r in current}
    assert {r['subject'] for r in current}


def test_archived_view_page_download_and_file_name(app, data, monkeypatch):
    _archive_colleague_subject(monkeypatch)
    client = _hod(app, data, monkeypatch)
    page = client.get('/hod/summary-excel?data=archived').get_data(as_text=True)
    assert 'ARCHIVED</span>' in page and 'name="data" value="archived"' in page
    assert 'Download archived summary' in page
    plain = client.get('/hod/summary-excel').get_data(as_text=True)
    assert 'ARCHIVED</span>' not in plain and 'name="data" value="archived"' not in plain
    response = client.get(f'/hod/summary-excel.xlsx?report={KEY}&data=archived&cols=teacher&cols=subject')
    assert '_ARCHIVED.xlsx' in response.headers['Content-Disposition']
    sheet = _book(response).worksheets[0]
    assert 'ColleagueSubject' in {c.value for row in sheet.iter_rows() for c in row}
    current = client.get(f'/hod/summary-excel.xlsx?report={KEY}&cols=teacher&cols=subject')
    assert '_ARCHIVED' not in current.headers['Content-Disposition']
    assert 'ColleagueSubject' not in {c.value for row in _book(current).worksheets[0].iter_rows() for c in row}
