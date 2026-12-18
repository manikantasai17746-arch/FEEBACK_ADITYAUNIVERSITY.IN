"""Score-band download: Phase-I and Phase-II side by side when the data holds both phases."""
import io

import pytest
from openpyxl import load_workbook

from feedback_system import band_excel, db
from test_band_excel_summary_layout import _book, _client, _data_rows, world  # noqa: F401
from test_teacher_report import NEW, _insert, _user, app, data  # noqa: F401

BOTH_HEADINGS = ['S.no', 'Staff Name', 'Employee ID', 'Subject Name', 'Section',
                 'Total Eligible Students', 'Responded Students', 'Phase-I %', 'Phase-II %',
                 'Subject Overall']


def _row(tid, name, emp, subject, sem, section, phase, score, responded=4, category='main'):
    return {'teacher_user_id': tid, 'teacher_name': name, 'teacher_emp_code': emp,
            'subject_name': subject, 'category': category, 'valid_responses': responded,
            'overall_score': score, 'eligible': 5, 'section': section, 'semester': sem,
            'academic_year': '2026-27', 'phase': phase}


def _mockup_rows():
    """The numbers of the mock-up: three teachers, one with two subjects."""
    return [
        _row(1, 'Anitha Chowdhury', 'EMP9125', 'Digital Communication', 'V', 'ECE - V-A', 'phase1', 94.17),
        _row(1, 'Anitha Chowdhury', 'EMP9125', 'Digital Communication', 'V', 'ECE - V-A', 'phase2', 69.29,
             responded=3),                                     # fewer answered in Phase-II
        _row(2, 'Karthik Iyer', 'EMP9139', 'Radar Systems', 'VII', 'ECE - VII-A', 'phase1', 72.50),
        _row(2, 'Karthik Iyer', 'EMP9139', 'Radar Systems', 'VII', 'ECE - VII-A', 'phase2', 89.29),
        _row(2, 'Karthik Iyer', 'EMP9139', 'Radar Systems', 'VII', 'ECE - VII-A', 'phase1', 70.00,
             responded=3, category='lab'),
        _row(2, 'Karthik Iyer', 'EMP9139', 'Radar Systems', 'VII', 'ECE - VII-A', 'phase2', 85.00,
             responded=3, category='lab'),
        _row(3, 'Kavya Patel', 'EMP9130', 'Information Theory and Coding', 'V', 'ECE - V-A', 'phase1', 82.50),
        _row(3, 'Kavya Patel', 'EMP9130', 'Information Theory and Coding', 'V', 'ECE - V-A', 'phase2', 73.57),
    ]


def _sheet(rows, columns=None):
    bands = [{'key': 'all', 'label': 'All', 'rows': rows}]
    data = band_excel.build_band_workbook(bands, 'Teachers by Score Band \u2014 All score bands',
                                          columns=columns)
    return load_workbook(io.BytesIO(data))['All bands']


def test_both_phases_become_one_side_by_side_row_per_subject():
    ws = _sheet(_mockup_rows(), columns=band_excel.DEFAULT_COLUMN_KEYS + ('overall',))
    assert ws['A1'].value == 'DEPARTMENT OF  ECE'
    assert ws['A2'].value.startswith('V, VII Sem Phase-I & II Feedback Summary Report(2026-27)')
    assert [c.value for c in ws[3]] == BOTH_HEADINGS + ['Overall Percentage']
    rows = _data_rows(ws)
    assert len(rows) == 4                                   # 8 phase rows -> 4 subject rows
    # S.no, name, id, subject, section, eligible, responded, P1, P2, Subject Overall, Overall
    anitha = next(r for r in rows if r[3] == 'Digital Communication')
    assert anitha[7:10] == (94.17, 69.29, 81.73)
    assert (anitha[5], anitha[6]) == (5, 4)                 # larger responded of the two phases
    assert ws['K7'].value == 81.73
    # Karthik: two subjects, merged S.no / name / id / Overall = mean of the two Subject Overall
    assert (ws['J5'].value, ws['J6'].value) == (80.90, 77.50)
    assert ws['K5'].value == 79.20
    assert {'A5:A6', 'B5:B6', 'C5:C6', 'K5:K6'} <= {str(m) for m in ws.merged_cells.ranges}
    # Kavya: 78.035 rounds half up to 78.04
    assert (ws['H4'].value, ws['I4'].value, ws['J4'].value, ws['K4'].value) == (82.50, 73.57, 78.04, 78.04)
    assert ws['H4'].number_format == '0.00' and ws['J4'].number_format == '0.00'


def test_a_single_phase_keeps_the_current_layout():
    one = [r for r in _mockup_rows() if r['phase'] == 'phase1']
    ws = _sheet(one)
    headings = [c.value for c in ws[3]]
    assert 'Phase' not in headings and 'Semester' not in headings        # no longer standard columns
    assert 'Phase-I %' in headings and 'Total Percentage' not in headings
    assert 'Phase-II %' not in headings and 'Subject Overall' not in headings
    assert ws['A2'].value.startswith('V, VII Sem Phase-I Feedback Summary Report(2026-27)')
    assert len(_data_rows(ws)) == 4                         # one row per form, as before


def test_a_subject_with_one_phase_shows_a_dash_and_uses_that_score():
    rows = [r for r in _mockup_rows() if not (r['category'] == 'lab' and r['phase'] == 'phase1')]
    ws = _sheet(rows, columns=band_excel.DEFAULT_COLUMN_KEYS + ('overall',))
    lab = next(r for r in _data_rows(ws) if r[4] == 'VII-A' and r[9] == 85.0)
    assert lab[7] == '-' and lab[8] == 85.0                 # no Phase-I row
    assert ws['K6'].value == pytest.approx((80.90 + 85.00) / 2)


def test_picked_columns_follow_the_same_substitution():
    ws = _sheet(_mockup_rows(), columns=['staff', 'phase', 'total', 'overall'])
    assert [c.value for c in ws[3]] == ['Staff Name', 'Phase-I %', 'Phase-II %', 'Subject Overall',
                                        'Overall Percentage']
    ws = _sheet(_mockup_rows(), columns=['staff', 'subject'])
    assert [c.value for c in ws[3]] == ['Staff Name', 'Subject Name']


def test_preview_and_pdf_use_the_same_side_by_side_rows(app, monkeypatch):
    monkeypatch.setattr(band_excel, 'enrich_band_rows', lambda bands: bands)
    bands = [{'key': 'all', 'label': 'All', 'rows': _mockup_rows()}]
    with app.app_context():
        first = band_excel.preview_payload(bands, 'Summary', limit=1)
        assert first['groups'][0]['overall'] == 78.04
        payload = band_excel.preview_payload(bands, 'Teachers by Score Band \u2014 All score bands')
        assert [c['key'] for c in payload['columns']][-3:] == ['phase1', 'phase2', 'subject_overall']
        assert 'phase' not in [c['key'] for c in payload['columns']]
        assert [g['overall'] for g in payload['groups']] == [78.04, 79.2, 81.73]
        assert payload['groups'][1]['rows'][0]['phase1'] == 72.5
        pdf = band_excel.build_band_summary_pdf(bands, 'Teachers by Score Band \u2014 All score bands')
    from pypdf import PdfReader
    text = PdfReader(io.BytesIO(pdf)).pages[0].extract_text()
    assert text.index('EMP9130') < text.index('EMP9139') < text.index('EMP9125')


def _add_phase2(app, world):
    """A Phase-II (score 100) form on the same class as the seeded Phase-I 'Maths' form."""
    with app.app_context():
        a = world['a']
        db.execute("""INSERT INTO dean_hod_phase_releases(branch_id, phase, published_at)
                       VALUES(?, 'phase2', '2026-01-01')""", (a,))
        first = db.query("""SELECT * FROM feedback_forms WHERE branch_id=? AND category='main'
                            AND subject_name='Maths' AND status='closed'""", (a,), one=True)
        fid2 = _insert("""INSERT INTO feedback_forms(title, branch_id, semester_id, status, session_id,
                          category, subject_name, phase) VALUES('Phase 2', ?, ?, 'closed', ?, 'main',
                          'Maths', 'phase2')""", (a, first['semester_id'], first['session_id']))
        db.execute('UPDATE feedback_forms SET snapshot_subject_name=subject_name WHERE id=?', (fid2,))
        db.execute('INSERT INTO form_sessions(form_id, session_id) VALUES(?,?)', (fid2, first['session_id']))
        db.execute("""INSERT INTO result_publications(form_id, session_id, is_published, published_at)
                       VALUES(?,?,1,'2026-01-01')""", (fid2, first['session_id']))
        qid = _insert("INSERT INTO form_questions(form_id, text, qtype, position) VALUES(?,'Q','rating',0)",
                      (fid2,))
        options = {label: _insert('INSERT INTO question_options(question_id, label, value, position) '
                                  'VALUES(?,?,?,?)', (qid, label, value, i))
                   for i, (label, value) in enumerate(NEW)}
        for i, label in enumerate(['Excellent', 'Excellent']):
            sub = _insert('INSERT INTO submissions(form_id, session_id, student_user_id) VALUES(?,?,?)',
                          (fid2, first['session_id'], _user('student', f'P2ROLL{i}')))
            db.execute('INSERT INTO answers(submission_id, question_id, option_id) VALUES(?,?,?)',
                       (sub, qid, options[label]))
        fid1 = first['id']
    return fid1, fid2


def test_download_route_merges_both_phases_but_one_phase_stays_as_is(app, world):
    """End to end through /hod/performance/bands/download.xlsx with real forms."""
    fid1, fid2 = _add_phase2(app, world)
    client = _client(app, world['hod'], 'hod')
    url = '/hod/performance/bands/download.xlsx'

    def maths_row(ws):
        return next(r for r in _data_rows(ws) if r[3] == 'Maths')

    only1 = _book(client.get(url, query_string={'form_id': fid1}))['All bands']
    only2 = _book(client.get(url, query_string={'form_id': fid2}))['All bands']
    for ws in (only1, only2):                               # one phase picked: unchanged layout
        headings = [c.value for c in ws[3]]
        assert 'Phase' not in headings and 'Subject Overall' not in headings
    p1 = maths_row(only1)[[c.value for c in only1[3]].index('Phase-I %')]
    p2 = maths_row(only2)[[c.value for c in only2[3]].index('Phase-II %')]

    both = _book(client.get(url))['All bands']              # All form names: both phases present
    headings = [c.value for c in both[3]]
    assert headings == BOTH_HEADINGS
    assert 'Phase-I & II Feedback Summary Report' in both['A2'].value
    row = maths_row(both)
    assert (row[7], row[8]) == (p1, p2)
    assert row[9] == pytest.approx((p1 + p2) / 2, abs=0.006)
    # every other subject only has Phase-I data: dash for Phase-II, Subject Overall == Phase-I
    other = next(r for r in _data_rows(both) if r[3] != 'Maths')
    assert other[8] == '-' and other[9] == other[7]


def test_a_band_filter_never_leaves_a_dash_for_a_phase_that_exists(app, world):
    """Phase-I (73.33) is in 'Below 75%', Phase-II (100) in 'Above 90%': each band file lists
    the subject in its own band but still shows BOTH phase scores."""
    fid1, fid2 = _add_phase2(app, world)
    client = _client(app, world['hod'], 'hod')
    url = '/hod/performance/bands/download.xlsx'

    low = client.get(url, query_string={'band': 'low'})
    assert 'Phase-I & II Feedback Summary Report' in low.headers['Content-Disposition']
    ws = _book(low)['All bands']
    assert [c.value for c in ws[3]] == BOTH_HEADINGS
    maths = next(r for r in _data_rows(ws) if r[3] == 'Maths')
    assert (maths[7], maths[8]) == (73.33, 100.0)           # Phase-II came from the other band
    assert maths[9] == pytest.approx(86.67, abs=0.006)

    ws = _book(client.get(url, query_string={'band': 'high'}))['All bands']
    maths = next(r for r in _data_rows(ws) if r[3] == 'Maths')
    assert (maths[7], maths[8]) == (73.33, 100.0)           # the screenshot case: Phase-I filled in
    assert maths[9] == pytest.approx(86.67, abs=0.006)
    # the band still decides which subjects are listed: the 62.5 'Maths Lab' row is not in 'high'
    assert all(r[3] != 'Maths Lab' for r in _data_rows(ws))

    one = _book(client.get(url, query_string={'band': 'low', 'form_id': fid1}))['All bands']
    assert 'Subject Overall' not in [c.value for c in one[3]]   # one phase picked: unchanged


def test_hidden_rows_only_fill_a_missing_phase_and_never_add_subjects():
    phase1 = band_excel._plain_sheet_rows(
        [r for r in _mockup_rows() if r['phase'] == 'phase1'])
    listed = band_excel._plain_sheet_rows(
        [r for r in _mockup_rows() if r['phase'] == 'phase2' and r['teacher_name'] != 'Kavya Patel'])
    merged = band_excel.merge_phases(listed, phase1)
    assert [m['teacher'] for m in merged] == ['Anitha Chowdhury', 'Karthik Iyer', 'Karthik Iyer']
    assert [(m['p1'], m['p2'], m['percent']) for m in merged] == [
        (94.17, 69.29, 81.73), (72.5, 89.29, 80.9), (70.0, 85.0, 77.5)]
    # nothing to fill from: one phase stays the plain single-phase rows
    assert band_excel.merge_phases(listed, []) is listed
    assert band_excel.merge_phases(phase1, []) is phase1
