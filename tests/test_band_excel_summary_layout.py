"""Teachers by Score Band Excel (HOD + Dean) uses the Feedback Summary Report layout."""
from helpers import performance_url
import io

import pytest
from openpyxl import load_workbook

from feedback_system import band_excel, db
from test_teacher_report import NEW, OLD, _form, _insert, _user, app, data  # noqa: F401

HEADINGS = ['S.no', 'Staff Name', 'Employee ID', 'Subject Name',
            'Section', 'Total Eligible Students', 'Responded Students',
            'Phase-I %']


@pytest.fixture()
def world(app, data):
    """HOD and Dean of both seeded departments, plus one more teacher scoring 100."""
    with app.app_context():
        db.execute(
            'INSERT INTO dean_hod_releases(branch_id,published_at,legacy_migrated) '
            'VALUES(?,CURRENT_TIMESTAMP,0)',
            (data['a'],))
        db.execute(
            'INSERT INTO dean_hod_releases(branch_id,published_at,legacy_migrated) '
            'VALUES(?,CURRENT_TIMESTAMP,0)',
            (data['b'],))
        for uid in (data['hod'], _user('dean', 'D1')):
            for branch in (data['a'], data['b']):
                _insert('INSERT INTO user_department_scopes(user_id, branch_id, is_primary) '
                        'VALUES(?,?,1)', (uid, branch))
        top = _user('teacher', 'E300')
        _form(data['a'], top, 'main', NEW, ['Excellent', 'Excellent'], subject='TopSubject')
        db.execute('UPDATE feedback_forms SET snapshot_subject_name=subject_name')
        db.execute("UPDATE users SET email='e100@example.edu' WHERE emp_code='E100'")
        dean = db.query("SELECT id FROM users WHERE emp_code='D1'", one=True)['id']
    return dict(data, dean=dean, top=top)


def _client(app, uid, role):
    client = app.test_client()
    with client.session_transaction() as session:
        session['uid'], session['role'] = uid, role
    return client


def _book(response):
    assert response.status_code == 200
    return load_workbook(io.BytesIO(response.data))


def _data_rows(ws):
    return [r for r in ws.iter_rows(min_row=4, values_only=True) if r[3]]


def test_layout_matches_the_summary_report(app, world):
    for role in ('hod', 'dean'):
        _check_layout(app, world, role)


def _check_layout(app, world, role):
    uid = world['hod'] if role == 'hod' else world['dean']
    book = _client(app, uid, role).get(f'/{role}/performance/bands/download.xlsx')
    book = _book(book)
    assert book.sheetnames[0] == 'All bands'
    ws = book['All bands']
    assert ws['A1'].value == 'DEPARTMENT OF  AAA, BBB'       # first line; no 'Applicable for ...'
    assert 'DEPARTMENT' not in ws['A2'].value and 'Applicable' not in ws['A2'].value
    assert 'Feedback Summary Report' in ws['A2'].value and '  TLP ' in ws['A2'].value
    assert [c.value for c in ws[3]] == HEADINGS
    assert ws.freeze_panes == 'A4'
    text = '\n'.join(str(c.value) for row in ws.iter_rows() for c in row if c.value is not None)
    for unwanted in ('ROLL', '@'):                           # no student identity, no e-mail column
        assert unwanted not in text


def test_rows_are_grouped_per_teacher_with_overall_percentage(app, world):
    ws = _book(_client(app, world['hod'], 'hod').get(
        '/hod/performance/bands/download.xlsx?cols=sno,staff,emp,subject,section,eligible,responded,total,overall'))['All bands']
    rows = list(ws.iter_rows(min_row=4, values_only=True))
    merged = {str(m) for m in ws.merged_cells.ranges}
    groups, start = [], None
    for i, r in enumerate(rows, 4):
        if not r[3]:
            break                                       # end of the table
        if r[1]:                                        # a new teacher starts here
            groups.append([i, []])
        groups[-1][1].append(r[7])
    assert len(groups) >= 3                             # E100, E200, E300
    for first, scores in groups:
        # Overall Percentage = mean of that teacher's listed rows, merged over them.
        assert ws.cell(first, 9).value == pytest.approx(round(sum(scores) / len(scores), 2))
        if len(scores) > 1:
            assert f'I{first}:I{first + len(scores) - 1}' in merged
            assert f'B{first}:B{first + len(scores) - 1}' in merged
    e100 = next(g for g in groups if ws.cell(g[0], 2).value == 'Name E100')
    assert 73.33 in [round(x, 2) for x in e100[1]] and 62.5 in e100[1]   # main + lab Maths
    # S.no counts teachers (not rows) and overall percentages increase.
    totals = [r[8] for r in rows if isinstance(r[0], int)]
    assert totals == sorted(totals)
    assert [r[0] for r in rows if isinstance(r[0], int)] == list(range(1, len(totals) + 1))


def test_eligible_responded_section_semester_and_category(app, world):
    ws = _book(_client(app, world['hod'], 'hod').get(
        '/hod/performance/bands/download.xlsx?category=lab'))['All bands']
    rows = _data_rows(ws)
    assert len(rows) == 1
    _s, name, emp, subject, section, eligible, responded, total = rows[0]
    assert (name, emp, subject) == ('Name E100', 'E100', 'Maths Lab')
    assert section.startswith('BCA-T') and 'AAA' not in section        # section only, no department code
    assert responded == 2 and eligible >= responded                   # never below responded
    assert total == pytest.approx(62.5)
    # Semester and Phase are no longer standard columns but still work when ticked.
    ticked = _book(_client(app, world['hod'], 'hod').get(
        '/hod/performance/bands/download.xlsx?category=lab&cols=staff,semester,phase'))['All bands']
    assert [x.value for x in ticked[3]] == ['Staff Name', 'Semester', 'Phase']
    assert [x.value for x in ticked[4]] == ['Name E100', 'I', 'Phase-I']  # every row says its phase


def test_band_sheets_and_filters_stay_the_same(app, world):
    client = _client(app, world['hod'], 'hod')
    book = _book(client.get('/hod/performance/bands/download.xlsx?band=low'))
    assert book.sheetnames == ['All bands']
    low = _data_rows(book['All bands'])
    assert low and all(r[7] <= 74.5 for r in low)
    assert 'TLP below 75 %' in book['All bands']['A2'].value
    notes = [r[0] for r in book['All bands'].iter_rows(values_only=True)
             if isinstance(r[0], str) and r[0].startswith(('HOD scope', 'Score band', 'Generated'))]
    assert notes == []                                                # filters affect rows, not sheet notes


def test_enrich_does_not_change_the_input_and_adds_summary_fields(app, world):
    from feedback_system.hod import _band_data
    with app.app_context():
        bands = _band_data([world['a']], None, None, None, None)
        before = [dict(r) for b in bands for r in b['rows']]
        enriched = band_excel.enrich_band_rows(bands)
        assert [dict(r) for b in bands for r in b['rows']] == before
        rows = [r for b in enriched for r in b['rows']]
        assert rows and all({'section', 'eligible', 'semester'} <= set(r) for r in rows)
        assert all(r['semester'] == 'I' and r['eligible'] >= (r['valid_responses'] or 0)
                   for r in rows)


# ----------------------------------------------------------------- column picker + preview
def test_pick_columns_is_safe_and_keeps_request_order():
    default = band_excel.DEFAULT_COLUMN_KEYS
    assert 'overall' not in default and 'total' in default
    assert band_excel.pick_columns() == default
    assert band_excel.pick_columns([]) == default
    assert band_excel.pick_columns(['nope', '']) == default            # nothing valid -> standard
    assert band_excel.pick_columns(['overall,staff,overall']) == ('overall', 'staff')
    assert band_excel.pick_columns(['email', 'sno', 'STAFF']) == ('email', 'sno', 'staff')
    assert 'email' not in default and 'email' in band_excel.ALL_COLUMN_KEYS


def test_semester_and_phase_are_optional_not_standard_columns():
    default = band_excel.DEFAULT_COLUMN_KEYS
    assert 'semester' not in default and 'phase' not in default
    assert {'semester', 'phase'} <= set(band_excel.ALL_COLUMN_KEYS)   # still selectable
    assert band_excel.pick_columns(['semester,phase']) == ('semester', 'phase')
    ticked = {key: on for key, _label, on in band_excel.column_options()}
    assert ticked['semester'] is False and ticked['phase'] is False
    assert [k for k, on in ticked.items() if on] == list(default)


def test_picker_dialog_ticks_the_same_standard_columns_as_the_download():
    """The dialog (band_excel_picker.js) and the server must agree on the standard columns."""
    import re
    from pathlib import Path
    js = (Path(band_excel.__file__).parent / 'static' / 'js' / 'band_excel_picker.js').read_text()
    cols = re.findall(r"\['([a-z_]+)', '[^']+', ([01])\]", js)
    assert [k for k, on in cols if on == '1'] == list(band_excel.DEFAULT_COLUMN_KEYS)
    assert {k for k, _on in cols} == set(band_excel.ALL_COLUMN_KEYS)


def test_excel_holds_only_the_ticked_columns(app, world):
    for role, uid in (('hod', world['hod']), ('dean', world['dean'])):
        c = _client(app, uid, role)
        ws = _book(c.get(f'/{role}/performance/bands/download.xlsx?cols=email,overall,staff')
                   )['All bands']
        assert [x.value for x in ws[3]] == ['Email', 'Overall Percentage', 'Staff Name']
        assert 'A1:C1' in {str(m) for m in ws.merged_cells.ranges}        # banner spans 3 columns
        rows = [r for r in ws.iter_rows(min_row=4, values_only=True) if r[0]]
        assert any(r[0] == 'e100@example.edu' and r[2] == 'Name E100' for r in rows)
        # no stray values outside the chosen columns
        assert all(ws.cell(r, 4).value is None for r in range(3, ws.max_row + 1))
        # the standard request is unchanged, and so are bad / empty ones
        for q in ('', '?cols=', '?cols=bogus,,x'):
            std = _book(c.get(f'/{role}/performance/bands/download.xlsx{q}'))['All bands']
            assert [x.value for x in std[3]] == HEADINGS


def test_selected_columns_work_per_band_and_with_the_other_filters(app, world):
    c = _client(app, world['hod'], 'hod')
    book = _book(c.get('/hod/performance/bands/download.xlsx?band=low&category=lab&cols=sno,subject,total'))
    assert book.sheetnames == ['All bands']
    for ws in book:
        assert [x.value for x in ws[3]] == ['S.no', 'Subject Name', 'Phase-I %']
    row = _data_rows_by(book['All bands'], 2)
    assert row and row[0][1] == 'Maths Lab' and row[0][2] == pytest.approx(62.5)


def _data_rows_by(ws, col):
    return [r for r in ws.iter_rows(min_row=4, values_only=True) if r[col - 1]]


def test_preview_is_the_same_data_as_the_file(app, world):
    for role, uid in (('hod', world['hod']), ('dean', world['dean'])):
        c = _client(app, uid, role)
        resp = c.get(f'/{role}/performance/bands/preview')
        assert resp.status_code == 200 and resp.mimetype == 'application/json'
        assert resp.headers['Cache-Control'] == 'no-store'
        pv = resp.get_json()
        assert [x['key'] for x in pv['columns']] == list(band_excel.DEFAULT_COLUMN_KEYS)
        assert pv['department'] == 'AAA, BBB' and pv['truncated'] is False
        ws = _book(c.get(f'/{role}/performance/bands/download.xlsx'))['All bands']
        file_rows = [r for r in ws.iter_rows(min_row=4, values_only=True) if r[3]]
        prev_rows = [r for g in pv['groups'] for r in g['rows']]
        assert len(prev_rows) == len(file_rows) == sum(len(g['rows']) for g in pv['groups'])
        assert [r['subject'] for r in prev_rows] == [r[3] for r in file_rows]
        assert [r['total'] for r in prev_rows] == [r[7] for r in file_rows]
        firsts = [r for r in ws.iter_rows(min_row=4, values_only=True) if r[1]]
        assert [g['staff'] for g in pv['groups']] == [r[1] for r in firsts]
        assert ws.max_column == 8
        # columns, band and filters are honoured exactly like the download
        pv = c.get(f'/{role}/performance/bands/preview?band=low&category=lab&cols=sno,phase,staff,email').get_json()
        assert [x['key'] for x in pv['columns']] == ['sno', 'phase', 'staff', 'email']
        assert [g['email'] for g in pv['groups']] == ['e100@example.edu']
        assert 'Below 75%' in pv['title']
        # the preview shows the same one-line heading as the PDF / Excel
        assert pv['heading'].endswith('Feedback Summary Report  TLP below 75 %') or 'TLP below 75 %' in pv['heading']


def test_preview_is_limited_and_guarded(app, world):
    with app.app_context():
        from feedback_system.hod import _band_data
        bands = _band_data([world['a'], world['b']], None, None, None, None)
        full = band_excel.preview_payload(bands, 'T')
        one = band_excel.preview_payload(bands, 'T', limit=1)
    assert full['total_teachers'] >= 3 and one['total_teachers'] == full['total_teachers']
    assert one['shown_teachers'] == 1 and one['truncated'] is True
    assert one['groups'][0]['staff'] == full['groups'][0]['staff']       # same lowest overall score
    hod = _client(app, world['hod'], 'hod')
    assert hod.get('/hod/performance/bands/preview?band=nope').status_code == 404
    assert app.test_client().get('/hod/performance/bands/preview').status_code in (302, 401, 403)
    assert hod.get('/dean/performance/bands/preview').status_code in (302, 401, 403)
    assert _client(app, world['dean'], 'dean').get(
        '/hod/performance/bands/preview').status_code in (302, 401, 403)
    teacher = _client(app, world['t'], 'teacher')
    assert teacher.get('/hod/performance/bands/preview').status_code in (302, 401, 403)
    assert teacher.get('/dean/performance/bands/preview').status_code in (302, 401, 403)
    text = str(full)
    assert 'ROLL' not in text                                              # no student identity


def test_pages_open_the_picker_from_every_excel_button(app, world):
    hod_page = _client(app, world['hod'], 'hod').get('/hod/performance/bands').get_data(as_text=True)
    dean_page = _client(app, world['dean'], 'dean').get(performance_url()).get_data(as_text=True)
    for page in (hod_page, dean_page):
        assert 'js/band_excel_picker.js' in page and 'js/band_pdf_notice.js' in page
        assert 'js-band-xlsx' in page
        assert 'js-band-xlsx js-band-pdf' not in page


def test_optional_columns_in_the_file_and_preview(app, world):
    keys = band_excel.ALL_COLUMN_KEYS
    for role, uid in (('hod', world['hod']), ('dean', world['dean'])):
        c = _client(app, uid, role)
        query = '?category=lab&cols=' + ','.join(keys)
        ws = _book(c.get(f'/{role}/performance/bands/download.xlsx{query}'))['All bands']
        row = dict(zip([x.value for x in ws[3]], [x.value for x in ws[4]]))
        assert row['Score Band'].startswith('Below 75%')
        assert row['Feedback Type'] == 'Lab Faculty Feedback'
        assert row['Not Responded Students'] == row['Total Eligible Students'] - 2
        assert row['Response Rate %'] == pytest.approx(200 / row['Total Eligible Students'])
        assert row['Department'] == 'AAA' and row['Phase'] == 'Phase-I'
        assert row['Subject Code'] == '-' and row['Academic Year'] == '-'
        assert row['Question of lab'] == pytest.approx(62.5)
        pv = c.get(f'/{role}/performance/bands/preview{query}').get_json()
        assert [x['label'] for x in pv['columns']] == [x.value for x in ws[3]]
        assert pv['groups'][0]['rows'][0]['q:Question of lab'] == pytest.approx(62.5)
        # across categories: one column per question, '-' where a form did not ask it
        ws = _book(c.get(f'/{role}/performance/bands/download.xlsx?cols=staff,questions'))['All bands']
        assert {'Question of main', 'Question of lab'} <= {x.value for x in ws[3]}
        assert any('-' in r for r in ws.iter_rows(min_row=4, values_only=True))


def test_phase_slug_names_the_phases_in_the_download_file_name(monkeypatch):
    forms = {1: {'phase': 'phase2'}, 2: {'phase': 'phase1'}, 3: {'phase': ''}}
    monkeypatch.setattr(band_excel, '_form_details', lambda ids: {i: forms[i] for i in ids})
    rows = lambda *ids: [{'rows': [{'form_id': i} for i in ids]}]      # noqa: E731
    assert band_excel.phase_slug(rows(1, 2)) == 'phase1_phase2'
    assert band_excel.phase_slug(rows(2)) == 'phase1'
    assert band_excel.phase_slug(rows(1)) == 'phase2'
    assert band_excel.phase_slug(rows(3)) == '' and band_excel.phase_slug(rows()) == ''


def test_percentage_heading_names_the_phase_only_when_the_file_has_one():
    assert band_excel.total_heading([{'phase': 'Phase-I'}, {'phase': 'Phase-I'}]) == 'Phase-I %'
    assert band_excel.total_heading([{'phase': 'Phase-II'}]) == 'Phase-II %'
    assert band_excel.total_heading([{'phase': 'Phase-I'}, {'phase': 'Phase-II'}]) == 'Total Percentage'
    assert band_excel.total_heading([{'phase': ''}]) == 'Total Percentage'
    assert band_excel.total_heading([]) == 'Total Percentage'
