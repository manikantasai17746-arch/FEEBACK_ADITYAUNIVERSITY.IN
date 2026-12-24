"""Subject-wise multi-round teacher feedback comparison (HOD + Dean pages, PDF)."""
import os
import tempfile

import pytest

from feedback_system import analytics, create_app, dean, hod, scoring
from feedback_system import db as db_module
from feedback_system.security import hash_password


def _row(form_id, subject, score, published, status='closed', teacher=7, title=None):
    return {
        'form_id': form_id, 'title': title or f'Round {form_id}', 'status': status,
        'published_at': published, 'subject_code': subject,
        'subject_name': f'{subject} name', 'teacher_user_id': teacher,
        'teacher_name': 'Dr. Rao', 'teacher_emp_code': 'T7',
        'overall_score': score, 'valid_responses': 12,
    }


ROWS = [
    # Subject A: three rounds, supplied out of order.
    _row(3, 'A', 90.0, '2026-10-20 10:00:00'),
    _row(1, 'A', 70.0, '2026-08-01 10:00:00'),
    _row(2, 'A', 80.0, '2026-09-10 10:00:00'),
    # Subject B: a single round, must never be mixed into A.
    _row(4, 'B', 60.0, '2026-09-15 10:00:00'),
    # Not comparable: still open, or no score yet.
    _row(5, 'A', 99.0, '2026-11-01 10:00:00', status='open'),
    _row(6, 'B', None, '2026-11-02 10:00:00'),
]


@pytest.fixture()
def fake_scores(monkeypatch):
    def fake(branch_ids, teacher_user_id=None, **kw):
        # Like the real query: only the requested teacher's forms come back.
        return [dict(r) for r in ROWS
                if teacher_user_id is None or r['teacher_user_id'] == teacher_user_id]
    monkeypatch.setattr(scoring, 'faculty_scores_for_branches', fake)
    # These synthetic score rows have no matching feedback_forms records.
    monkeypatch.setattr(analytics, '_without_archived_scores', lambda rows: rows)
    monkeypatch.setattr(hod, '_hod_active_score_rows', lambda rows: rows)   # used by the Dean pages


def test_subjects_are_kept_separate_and_ordered_by_date(fake_scores):
    (profile,) = analytics.build_teacher_profiles([1])
    assert profile['subject_count'] == 2
    a, b = profile['subjects']
    assert (a['subject_code'], b['subject_code']) == ('A', 'B')
    assert [r['score'] for r in a['rounds']] == [70.0, 80.0, 90.0]
    assert [r['step_change'] for r in a['rounds']] == [None, 10.0, 10.0]
    assert a['net_change'] == 20.0 and a['net_trend'] == 'Improved'
    assert a['average_score'] == 80.0
    # Open / unscored rounds are ignored, and B is not affected by A.
    assert a['round_count'] == 3 and b['round_count'] == 1
    assert b['average_score'] == 60.0
    assert b['net_change'] is None and b['net_trend'] == '—'


def test_band_uses_the_performance_page_bands(fake_scores):
    a, b = analytics.build_teacher_profiles([1])[0]['subjects']
    assert a['band']['label'] == 'Below 90% (74.6 – 89.5%)'      # 80.0 sits in the middle band
    assert b['band']['label'] == 'Below 75% (0 – 74.5%)'


def test_declined_and_no_change_trends():
    assert analytics.trend_label(-3.0) == 'Declined'
    assert analytics.trend_label(0.0) == 'No change'
    assert analytics.trend_label(None) == '—'


def test_search_and_empty_scope(fake_scores):
    assert analytics.build_teacher_profiles([1], q='no such person') == []
    assert len(analytics.build_teacher_profiles([1], q='t7')) == 1
    assert analytics.build_teacher_profiles([]) == []


# --------------------------------------------------------------------------- #
# Pages
# --------------------------------------------------------------------------- #
@pytest.fixture(scope='module')
def app():
    tmpdir = tempfile.mkdtemp(prefix='ffs-comparison-')
    application = create_app({
        'TESTING': True, 'DATABASE': os.path.join(tmpdir, 'test.db'),
        'DATABASE_URL': None, 'SECRET_KEY': 'test-secret-comparison',
        'AUTO_IMPORT': False, 'ADMIN_EMAIL': 'admin@college.edu',
        'ADMIN_PASSWORD': 'admin123', 'REQUIRE_ACCOUNT_SETUP': False,
    })
    with application.app_context():
        db_module.execute("INSERT INTO academic_years(id, name) VALUES(901, '2030-31')")
    return application


def _user(role, code):
    db_module.execute(
        """INSERT INTO users(role, username, emp_code, name, email, password_hash,
                             is_active, onboarding_complete)
           VALUES(?,?,?,?,?,?,1,1)""",
        (role, code, code, 'Dr. Rao' if role == 'teacher' else code,
         f'{code.lower()}@t.edu', hash_password('pass12345')))
    return db_module.query('SELECT id FROM users WHERE username=?', (code,), one=True)['id']


@pytest.mark.parametrize('role, module, scope_fn', [
    ('hod', hod, '_hod_branches'),
    ('dean', dean, '_dean_branches'),
])
def test_pages_and_pdf_render(app, monkeypatch, fake_scores, role, module, scope_fn):
    monkeypatch.setattr(module, scope_fn, lambda user: [{'id': 1, 'code': 'X', 'name': 'X'}])
    with app.app_context():
        uid = _user(role, f'CMP_{role}')
        teacher_id = _user('teacher', f'CMP_T_{role}')
    # The stubbed scores use teacher id 7; point the stub rows at the real teacher.
    for r in ROWS:
        r['teacher_user_id'] = teacher_id

    client = app.test_client()
    with client.session_transaction() as sess:
        sess['uid'] = uid

    if role == 'hod':
        for row in ROWS:
            if row['form_id'] in (1, 2, 4):
                monkeypatch.setitem(row, 'phase', 'phase1' if row['form_id'] == 1 else 'phase2')
    page = client.get(f'/{role}/comparison?academic_year_id=901')
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert 'Dr. Rao' in html and 'A name' in html and 'B name' in html
    if role == 'hod':
        assert 'hod-comparison.css' in html and 'hod_comparison.js' in html
        assert 'data-trend="Improved"' in html and '+10.0 pp' in html
        assert 'data-trend="Single phase"' in html
        assert '<th>Phase 1</th><th>Phase 2</th>' in html
        assert 'Other forms' in html and 'Round 3' in html
        subject_b = html.split('<table class="cmp-table">', 1)[1].split('B name', 1)[1].split('</tr>', 1)[0]
        phase1, phase2 = subject_b.split('Phase 2</small>')
        assert '60.0%' not in phase1 and '60.0%' in phase2.split('</td>', 1)[0]
        assert 'data-filter="Declined"' in html and 'data-filter="No change"' in html
        assert 'Download comparison PDF' in html and 'name="semester_id"' in html
        empty = client.get('/hod/comparison?academic_year_id=901&q=absent&category=lab').get_data(as_text=True)
        assert 'No teacher has closed' in empty and 'data-trend=' not in empty
        assert 'name="category" value="lab"' in empty
    else:
        assert 'hod_comparison.js' in html and 'hod-comparison.css' in html
        assert '<th>Phase 1</th><th>Phase 2</th>' in html and 'data-band-panel' not in html
        assert 'name="timetable"' in html and 'name="hod_id"' in html
        assert '/dean/comparison/pdf/all' in html and '/hod/comparison' not in html

    detail = client.get(f'/{role}/comparison/teacher/{teacher_id}')
    assert detail.status_code == 200
    html = detail.get_data(as_text=True)
    assert 'Round 1' in html and 'Improved' in html
    assert f'/{role}/comparison/pdf/teacher' in html

    for url in (f'/{role}/comparison/pdf/teacher?teacher_id={teacher_id}',
                f'/{role}/comparison/pdf/all'):
        pdf = client.get(url)
        assert pdf.status_code == 200
        assert pdf.mimetype == 'application/pdf'
        assert pdf.data.startswith(b'%PDF')

    assert client.get(f'/{role}/comparison/pdf/bogus').status_code == 404
    assert client.get(f'/{role}/comparison/pdf/teacher').status_code == 400
    assert client.get(f'/{role}/comparison/teacher/999999').status_code == 404


def test_other_roles_cannot_open_the_pages(app):
    client = app.test_client()
    assert client.get('/hod/comparison?academic_year_id=901').status_code in (302, 401, 403)
    assert client.get('/dean/comparison').status_code in (302, 401, 403)


# --------------------------------------------------------------------------- #
# Dean-level Multi-round Comparison: score bands, department filter, rounds page
# --------------------------------------------------------------------------- #
def _dean_client(app, monkeypatch, code):
    branches = [{'id': 1, 'code': 'CSE', 'name': 'Computer Science'},
                {'id': 2, 'code': 'ECE', 'name': 'Electronics'}]
    monkeypatch.setattr(dean, '_dean_branches', lambda user: branches)
    with app.app_context():
        uid = _user('dean', code)
        teacher_id = _user('teacher', code + '_T')
    for r in ROWS:
        r['teacher_user_id'] = teacher_id
    client = app.test_client()
    with client.session_transaction() as sess:
        sess['uid'] = uid
    return client, teacher_id


def test_dean_comparison_shows_bands_and_filters(app, monkeypatch, fake_scores):
    client, teacher_id = _dean_client(app, monkeypatch, 'CMP_DEAN_B')
    html = client.get('/dean/comparison?branch_id=1').get_data(as_text=True)
    assert 'Teachers by Score Band' in html
    assert 'Compare performance' in html
    assert f'/dean/comparison/rounds/{teacher_id}' in html
    # The grouped teacher cell retains links to both reports.
    assert f'/dean/teachers/{teacher_id}/stats' in html and '>Stats</a>' in html
    # Semester, category and department filters are present.
    assert 'All semesters' in html and 'Theory Faculty' in html and 'Lab Faculty' in html
    assert 'All departments' in html and '>CSE — ' in html and '>ECE — ' in html
    # The Dean page must not carry the HOD e-mail form.
    assert 'performance_bands_send' not in html and '/hod/performance/bands/send' not in html


def test_dean_comparison_ignores_out_of_scope_department(app, monkeypatch, fake_scores):
    client, _ = _dean_client(app, monkeypatch, 'CMP_DEAN_S')
    # branch 99 is not one of the Dean's departments: treated as "all departments".
    page = client.get('/dean/comparison?branch_id=99')
    assert page.status_code == 200
    assert 'Teachers by Score Band' not in page.get_data(as_text=True)
    # A real department filter and an unknown category both render safely.
    assert client.get('/dean/comparison?branch_id=1&category=lab').status_code == 200
    assert client.get('/dean/comparison?category=bogus').status_code == 200


def test_dean_round_comparison_page(app, monkeypatch, fake_scores):
    client, teacher_id = _dean_client(app, monkeypatch, 'CMP_DEAN_R')
    monkeypatch.setattr(hod, '_round_rows', lambda ids, ay=None, sem=None: [
        dict(r, timetable_id=1, category='main') for r in ROWS])
    page = client.get(f'/dean/comparison/rounds/{teacher_id}')
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert 'Back to comparison' in html and '/dean/comparison' in html
    assert '/hod/comparison' not in html
    assert client.get('/dean/comparison/rounds/999999').status_code == 404
    assert 'dean-rounds.css' in html and 'Score history' in html
    assert 'Score history in publication order' in html
    rows = [dict(_row(i, 'CS', 87, '2026-10-01', teacher=teacher_id),
                 category=role, phase='phase2', timetable_id=i, class_code=f'Time Table-{i}')
            for i, role in enumerate(('second', 'lab', 'main'), 1)]
    monkeypatch.setattr(hod, '_round_rows', lambda ids, ay=None, sem=None: rows)
    html = client.get(f'/dean/comparison/rounds/{teacher_id}?branch_id=1').get_data(as_text=True)
    assert html.index('data-role="main"') < html.index('data-role="lab"') < html.index('data-role="second"')
    assert html.count('class="dr-track"') == 3 and 'Score history in publication order' not in html
    assert 'Phase 2' in html and 'Time Table-3' in html and '/dean/comparison?branch_id=1' in html



def test_hod_all_faculty_groups_roles_and_preserves_each_score(app, fake_scores, monkeypatch):
    monkeypatch.setattr(hod, '_hod_branches', lambda user: [{'id': 1, 'code': 'X', 'name': 'X'}])
    with app.app_context():
        uid = _user('hod', 'GROUP_HOD')
        tid = _user('teacher', 'GROUP_TEACHER')
    rows = [dict(_row(i, code, score, '2026-10-01', teacher=tid),
                 category=role, phase='phase2', timetable_id=1)
            for i, (code, role, score) in enumerate(
                [('A', 'main', 81), ('A', 'lab', 83), ('B', 'second', 85)], 1)]
    monkeypatch.setattr('test_comparison.ROWS', rows)
    client = app.test_client()
    with client.session_transaction() as session:
        session['uid'] = uid
    html = client.get('/hod/comparison?academic_year_id=901').get_data(as_text=True)
    table = html.split('<table class="cmp-table">')[1].split('</table>')[0]
    # Count the visible teacher link separately from its download tooltip and accessible label.
    assert table.count('>Dr. Rao</a>') == 1 and table.count('data-trend=') == 3
    assert table.count('class="cmp-teacher-download"') == 1
    # No band list is drawn on this page: the band buttons filter the table instead.
    assert 'data-band-panel' not in html and 'class="band-name"' not in html
    assert 'rowspan="3"' in table and '<th>Type</th>' in table
    assert 'Below 90% (74.6' in html and 'class="band-count">1 teacher<' in html
    assert 'Middle band' not in html
    all_table = table
    for row in rows:
        role = row['category']
        assert f'class="cmp-role">{role.title()}</span>' in all_table
        html = client.get('/hod/comparison?academic_year_id=901&category=' + role).get_data(as_text=True)
        table = html.split('<table class="cmp-table">')[1].split('</table>')[0]
        assert table.count('data-trend=') == 1 and 'cmp-role' not in html
        assert f"{row['overall_score']:.1f}%" in table


def test_comparison_keeps_phase_two_sections_separate(app, fake_scores, monkeypatch):
    monkeypatch.setattr(hod, '_hod_branches', lambda user: [{'id': 1, 'code': 'X', 'name': 'X'}])
    with app.app_context():
        uid = _user('hod', 'MATRIX_HOD')
        tid = _user('teacher', 'MATRIX_TEACHER')
    rows = [dict(_row(i, 'CS', score, '2026-10-01', teacher=tid), category='lab',
                 phase='phase2', timetable_id=i, class_code=f'CS-{i}')
            for i, score in enumerate((92.1, 90.4), 1)]
    monkeypatch.setattr('test_comparison.ROWS', rows)
    client = app.test_client()
    with client.session_transaction() as session:
        session['uid'] = uid
    html = client.get('/hod/comparison?academic_year_id=901&category=lab').get_data(as_text=True)
    table = html.split('<table class="cmp-table">')[1].split('</table>')[0]
    assert '<th>Subject</th><th>Timetable</th>' in table and '<th>Type</th>' not in table
    assert table.count('class="cmp-timetable"') == 2
    for code in ('CS-1', 'CS-2'):
        assert f'Timetable</small>{code}' in table
    assert table.count('data-trend="Single phase"') == 2 and 'Declined' not in table
    assert 'rowspan="2"' in table and 'class="band-count">1 teacher<' in html


def test_comparison_timetable_recomputes_shared_form_scores(app, fake_scores, monkeypatch):
    from feedback_system import services

    monkeypatch.setattr(hod, '_hod_branches', lambda user: [{'id': 1, 'code': 'X', 'name': 'X'}])
    with app.app_context():
        uid = _user('hod', 'FILTER_HOD')
        tid = _user('teacher', 'FILTER_TEACHER')
    rows = [dict(_row(1, 'CS', 65, '2026-10-01', teacher=tid), category='main',
                 phase='phase1', timetable_id=1, class_code='SEC-A')]
    monkeypatch.setattr('test_comparison.ROWS', rows)
    monkeypatch.setattr(hod, '_timetable_code_options', lambda ids, sem: ['SEC-A', 'SEC-B'])
    monkeypatch.setattr(hod, '_timetable_ids_for_code', lambda ids, sem, code: {2} if code == 'SEC-B' else {1})
    monkeypatch.setattr(services, 'teacher_form_session_ids', lambda teacher, fid: [11, 22])
    monkeypatch.setattr(services, 'sessions_by_section', lambda ids: [
        dict(timetable_id=1, timetable='SEC-A', session_ids=[11]),
        dict(timetable_id=2, timetable='SEC-B', session_ids=[22])])

    def scores(fid, min_responses, session_ids):
        assert session_ids == [22]
        return dict(overall_score=96, valid_responses=10, criteria=[])

    monkeypatch.setattr(scoring, 'compute_form_scores', scores)
    client = app.test_client()
    with client.session_transaction() as session:
        session['uid'] = uid
    html = client.get('/hod/comparison?timetable=SEC-B').get_data(as_text=True)
    assert '<option value="SEC-B" selected>' in html
    assert 'name="timetable" value="SEC-B"' in html and 'timetable=SEC-B' in html
    table = html.split('<table class="cmp-table">')[1].split('</table>')[0]
    assert 'SEC-B' in table and 'SEC-A' not in table and '96.0%' in table
    assert '65.0%' not in table and 'data-band-panel' not in html
    detail = client.get(f'/hod/comparison/teacher/{tid}?timetable=SEC-B').get_data(as_text=True)
    assert '96.0%' in detail and 'timetable=SEC-B' in detail
    assert client.get('/hod/comparison?timetable=unassigned').status_code == 400

    monkeypatch.setattr(dean, '_dean_branches', lambda user: [{'id': 1, 'code': 'X', 'name': 'X'}])
    with app.app_context():
        dean_id = _user('dean', 'FILTER_DEAN')
    with client.session_transaction() as session:
        session['uid'] = dean_id
    html = client.get('/dean/comparison?timetable=SEC-B').get_data(as_text=True)
    assert '96.0%' in html and 'class="band-count">1 teacher<' in html
    assert '96.0%' in client.get(f'/dean/comparison/teacher/{tid}?timetable=SEC-B').get_data(as_text=True)
    assert client.get('/dean/comparison?timetable=unassigned').status_code == 400
    assert client.get('/dean/comparison/pdf/all?timetable=unassigned').status_code == 400
    pdf = client.get('/dean/comparison/pdf/all?timetable=SEC-B&trend=Improved')
    assert 'No closed feedback rounds' in _pdf_text(pdf.data)


def test_subject_table_carries_what_the_filter_buttons_need(app, fake_scores, monkeypatch):
    """Rows know their trend and score band, the tiles can be empty-but-clickable, and the faculty
    buttons return to the table after their reload."""
    monkeypatch.setattr(hod, '_hod_branches', lambda user: [{'id': 1, 'code': 'X', 'name': 'X'}])
    with app.app_context():
        uid = _user('hod', 'BTN_HOD')
        tid = _user('teacher', 'BTN_TEACHER')
    rows = [dict(_row(i, code, score, '2026-10-01', teacher=tid),
                 category='main', phase=phase, timetable_id=1)
            for i, (code, phase, score) in enumerate(
                [('A', 'phase1', 70.0), ('A', 'phase2', 92.0), ('B', 'phase1', 80.0), ('C', 'phase1', 60.0)], 1)]
    monkeypatch.setattr('test_comparison.ROWS', rows)
    client = app.test_client()
    with client.session_transaction() as session:
        session['uid'] = uid
    html = client.get('/hod/comparison?academic_year_id=901').get_data(as_text=True)
    table = html.split('<table class="cmp-table">')[1].split('</table>')[0]
    # A averages 81 -> mid band, improved by 22 pp; B 80 -> mid; C 60 -> low (both single phase)
    assert 'data-trend="Improved" data-band="mid"' in table
    assert table.count('data-trend="Single phase" data-band="mid"') == 1
    assert table.count('data-trend="Single phase" data-band="low"') == 1
    # band cards the rows can be matched with
    for key in ('low', 'mid', 'high'):
        assert f'data-band="{key}"' in html.split('class="band-tabs"')[1]
    # tiles: none disabled in the markup, clear button and empty message exist
    assert 'data-filter="Declined" aria-pressed="false"' in html and ' disabled' not in html.split('cmp-trends', 1)[1].split('</div>', 1)[0]
    assert 'class="cmp-clear"' in html and 'class="cmp-empty"' in html
    # the faculty buttons come back to the table
    nav = html.split('class="cmp-cats"')[1].split('</nav>')[0]
    assert nav.count('#subjects"') == 4
    js = client.get('/static/js/hod_comparison.js').get_data(as_text=True)
    assert "document.querySelectorAll('.band-tab')" in js and 'button.disabled' not in js


def test_all_faculty_band_cards_place_each_subject_block_across_the_card(app):
    """Regression: an unplaced .cmp-assignment fell into the 72px photo column and overlapped the name."""
    css = app.test_client().get('/static/css/hod-comparison.css').get_data(as_text=True)
    assert '.cmp .band-card .cmp-assignment {' in css and 'grid-column: 1 / -1; min-width: 0;' in css
    assert '.cmp .band-card .band-info { grid-column: 2 / -1; }' in css
    assert '.cmp .band-card .cmp-assignment .band-score { grid-column: 2; grid-row: 1 / span 2; }' in css


def test_comparison_band_buttons_filter_the_subject_table_without_a_band_panel(app, fake_scores, monkeypatch):
    """Clicking a score band narrows Performance by subject; no separate band list opens above it."""
    monkeypatch.setattr(hod, '_hod_branches', lambda user: [{'id': 1, 'code': 'X', 'name': 'X'}])
    with app.app_context():
        uid = _user('hod', 'NOPANEL_HOD')
    client = app.test_client()
    with client.session_transaction() as session:
        session['uid'] = uid
    html = client.get('/hod/comparison?academic_year_id=901').get_data(as_text=True)
    assert 'data-band-panel' not in html and 'No teachers in this score band yet' not in html
    assert 'class="band-tab' in html and 'id="subjects"' in html
    js = client.get('/static/js/hod_comparison.js').get_data(as_text=True)
    assert "scrollIntoView" in js and "'#subjects'" in js


def test_hod_teacher_page_orders_main_then_lab_then_second_as_chart_cards(app, fake_scores, monkeypatch):
    monkeypatch.setattr(hod, '_hod_branches', lambda user: [{'id': 1, 'code': 'X', 'name': 'X'}])
    with app.app_context():
        uid = _user('hod', 'ORDER_HOD')
        tid = _user('teacher', 'ORDER_TEACHER')
    # Deliberately listed second, lab, main: the page must still show main, lab, second.
    rows = [dict(_row(i, code, score, '2026-10-01', teacher=tid),
                 category=role, phase='phase2', timetable_id=1)
            for i, (code, role, score) in enumerate(
                [('B', 'second', 85), ('A', 'lab', 83), ('A', 'main', 81)], 1)]
    monkeypatch.setattr('test_comparison.ROWS', rows)
    client = app.test_client()
    with client.session_transaction() as session:
        session['uid'] = uid
    html = client.get(f'/hod/comparison/teacher/{tid}').get_data(as_text=True)
    roles = [part.split('"', 1)[0] for part in html.split('data-role="')[1:]]
    assert roles == ['main', 'lab', 'second']
    assert 'Feedback by phase' in html and html.count('class="cmpt-chart"') == 3
    assert 'View score history' in html and 'Single phase' in html and 'No score' in html


def _pdf_text(data):
    import io
    from pypdf import PdfReader
    return '\n'.join(page.extract_text() for page in PdfReader(io.BytesIO(data)).pages)


def test_hod_comparison_download_is_the_all_teachers_pdf_and_follows_band_and_trend(
        app, monkeypatch, fake_scores):
    monkeypatch.setattr(hod, '_hod_branches', lambda user: [{'id': 1, 'code': 'X', 'name': 'X'}])
    with app.app_context():
        uid = _user('hod', 'CMP_PDF_HOD')
        teacher_id = _user('teacher', 'CMP_PDF_T')
    for row in ROWS:
        monkeypatch.setitem(row, 'teacher_user_id', teacher_id)
    client = app.test_client()
    with client.session_transaction() as sess:
        sess['uid'] = uid

    # The page button is now the comparison PDF, carrying the page's own filters.
    page = client.get('/hod/comparison?academic_year_id=901&q=rao').get_data(as_text=True)
    assert 'js-comparison-pdf' in page and 'Download comparison PDF' in page
    assert '/hod/comparison/pdf/all?' in page and 'q=rao' in page
    assert 'Download all bands' not in page and 'js-band-xlsx' not in page

    def pdf(query=''):
        r = client.get('/hod/comparison/pdf/all' + query)
        assert r.status_code == 200 and r.mimetype == 'application/pdf'
        return _pdf_text(r.data)

    everything = pdf()
    assert 'Subject-wise Feedback Comparison' in everything
    assert 'A name' in everything and 'B name' in everything and 'Dr. Rao' in everything
    low = analytics.band_for(60.0)['key']             # subject B (60%) is the only one in this band
    only_low = pdf(f'?band={low}')
    assert 'B name' in only_low and 'A name' not in only_low
    improved = pdf('?trend=Improved')
    assert 'A name' in improved and 'B name' not in improved
    single = pdf('?trend=Single+phase')
    assert 'B name' in single and 'A name' not in single
    nothing = pdf(f'?band={low}&trend=Improved')
    assert 'A name' not in nothing and 'B name' not in nothing
    assert 'No closed feedback rounds' in nothing
    unknown = pdf('?band=bogus')                      # an unknown band matches nothing
    assert 'A name' not in unknown and 'B name' not in unknown


def test_comparison_pdf_shows_the_teachers_photo_and_no_generated_row(
        app, monkeypatch, fake_scores):
    import io
    from PIL import Image as PILImage
    from pypdf import PdfReader
    monkeypatch.setattr(hod, '_hod_branches', lambda user: [{'id': 1, 'code': 'X', 'name': 'X'}])
    with app.app_context():
        uid = _user('hod', 'CMP_PHOTO_HOD')
        teacher_id = _user('teacher', 'CMP_PHOTO_T')
    for row in ROWS:
        monkeypatch.setitem(row, 'teacher_user_id', teacher_id)
    client = app.test_client()
    with client.session_transaction() as sess:
        sess['uid'] = uid

    def fetch(url):
        r = client.get(url)
        assert r.status_code == 200
        reader = PdfReader(io.BytesIO(r.data))
        text = '\n'.join(page.extract_text() for page in reader.pages)
        return text, sum(len(page.images) for page in reader.pages)

    url = f'/hod/comparison/pdf/teacher?teacher_id={teacher_id}'
    for target in (url, '/hod/comparison/pdf/all'):
        text, images = fetch(target)
        assert 'Generated' not in text and 'Faculty Name' in text or 'Teachers' in text
        assert images == 1                                  # the university logo only

    buf = io.BytesIO()
    PILImage.new('RGB', (60, 80), (30, 90, 160)).save(buf, format='JPEG')
    with app.app_context():
        db_module.execute(
            "INSERT OR REPLACE INTO employee_photos(emp_code, filename, mime, data, size_bytes) "
            "VALUES('T7','t7.jpg','image/jpeg',?,?)", (buf.getvalue(), len(buf.getvalue())))
    for target in (url, '/hod/comparison/pdf/all'):
        text, images = fetch(target)
        assert images == 2 and 'Generated' not in text      # logo + the teacher's photo
        assert 'Dr. Rao' in text


def test_all_teachers_pdf_has_one_teacher_per_page_with_the_photo_in_the_name_box(
        app, fake_scores):
    import copy
    import io
    from PIL import Image as PILImage
    from pypdf import PdfReader
    from feedback_system import reports
    buf = io.BytesIO()
    PILImage.new('RGB', (60, 80), (30, 90, 160)).save(buf, format='JPEG')
    with app.app_context():
        db_module.execute(
            "INSERT OR REPLACE INTO employee_photos(emp_code, filename, mime, data, size_bytes) "
            "VALUES('PG1','pg1.jpg','image/jpeg',?,?)", (buf.getvalue(), len(buf.getvalue())))
        (base,) = analytics.build_teacher_profiles([1])
        people = [dict(copy.deepcopy(base), teacher_name=n, teacher_emp_code=c)
                  for n, c in (('Dr One', 'PG1'), ('Dr Two', 'PG2'), ('Dr Three', 'PG3'))]
        data = reports.build_comparison_pdf(people, 'Subject-wise Feedback Comparison',
                                            subtitle='Closed feedback rounds only.')
    pages = PdfReader(io.BytesIO(data)).pages
    assert len(pages) == 3                                     # one teacher on each page
    for page, name in zip(pages, ('Dr One (PG1)', 'Dr Two (PG2)', 'Dr Three (PG3)')):
        text = page.extract_text()
        assert name in text and 'Faculty Name' in text
        assert 'Subject-wise Feedback Comparison' in text      # each page starts like the single PDF
        assert 'Teachers' not in text                          # no teacher-count box
    # Logo on every page; the photo only on the page of the teacher who has one.
    assert [len(page.images) for page in pages] == [2, 1, 1]

def test_dean_teacher_chart_order_and_filter(app, fake_scores, monkeypatch):
    client, tid = _dean_client(app, monkeypatch, 'DEAN_CHARTS')
    rows = [dict(_row(i, code, 80 + i, '2026-10-01', teacher=tid),
                 category=role, phase='phase2', timetable_id=1)
            for i, (code, role) in enumerate([('A', 'second'), ('Z', 'lab'), ('Z', 'main')], 1)]
    monkeypatch.setattr('test_comparison.ROWS', rows)
    url = f'/dean/comparison/teacher/{tid}'
    html = client.get(url).get_data(as_text=True)
    assert html.count('class="cmpt-chart"') == 3
    assert html.index('data-role="main"') < html.index('data-role="lab"') < html.index('data-role="second"')
    assert '/dean/comparison/pdf/teacher' in html and '/hod/comparison' not in html
    query = '?branch_id=1&category=lab'
    listing = client.get('/dean/comparison' + query).get_data(as_text=True)
    link = listing.split(f'href="{url}?', 1)[1].split('"', 1)[0]
    assert 'branch_id=1' in link and 'category=lab' in link
    lab = client.get(url + query).get_data(as_text=True)
    assert lab.count('class="cmpt-chart"') == 1 and 'data-role="lab"' in lab


@pytest.mark.parametrize('role', ['hod', 'dean'])
def test_comparison_waits_for_selection(app, monkeypatch, role):
    with app.app_context():
        uid = _user(role, 'EMPTY_' + role)
    client = app.test_client()
    with client.session_transaction() as sess:
        sess['uid'] = uid

    def unexpected(*args, **kwargs):
        pytest.fail('Comparison must not fetch scores before a filter is selected')

    monkeypatch.setattr(analytics, 'build_teacher_profiles', unexpected)
    monkeypatch.setattr(hod, '_band_data', unexpected)
    monkeypatch.setattr(dean, '_dean_branches', lambda user: [{'id': 1, 'name': 'Dept', 'code': 'X'}])
    monkeypatch.setattr(hod, '_hod_branches', lambda user: [{'id': 1, 'name': 'Dept', 'code': 'X'}])
    for query in ('', '?branch_id=', '?academic_year_id=&semester_id=&timetable=',
                  '?academic_year_id=999999', '?q=rao&category=main'):
        response = client.get(f'/{role}/comparison' + query)
        assert response.status_code == 200
        html = response.get_data(as_text=True)
        assert ('name="teacher"' in html) == (role == 'dean')
        assert '<select name="academic_year_id"' not in html
        assert 'name="semester_id"' in html
        assert 'Select at least one filter' in html and 'id="cmp-timetable"' in html
        assert 'id="subjects"' not in html and 'Teachers by Score Band' not in html
        assert 'Download comparison PDF' not in html and 'Dr. Rao' not in html


def test_dean_teacher_lookup_across_departments(app, fake_scores, monkeypatch):
    client, tid = _dean_client(app, monkeypatch, 'LOOKUP_DEAN')
    branches = [dict(id=i, code=code, name=code) for i, code in [(1, 'CSE'), (2, 'ECE')]]
    monkeypatch.setattr(dean, '_dean_branches', lambda user, all_departments=False:
                        branches if all_departments else branches[:1])
    owners = [dict(id=i, name=f'Owner{i}', branch_ids={i}, whole_dept=True,
                   triples=set(), timetable_ids=set()) for i in (1, 2)]
    monkeypatch.setattr(dean, '_band_hods', lambda user, all_departments=False:
                        owners if all_departments else owners[:1])
    rows = [dict(_row(i, 'CS', 70 + i, '2026-09-01', teacher=tid),
                 branch_id=i, class_code='A', category='main', phase='phase1') for i in (1, 2, 3)]
    rows.append(dict(rows[0], teacher_user_id=tid + 1, teacher_name='Other', teacher_emp_code='T70',
                     subject_name='Rao', form_id=4))

    def scores(ids, teacher_user_id=None, **kw):
        assert set(ids) == {1, 2}
        return [r for r in rows if r['branch_id'] in ids and
                (not teacher_user_id or teacher_user_id == r['teacher_user_id'])]

    monkeypatch.setattr(scoring, 'faculty_scores_for_branches', scores)
    for term in ('t7', 'RAO'):
        html = client.get('/dean/comparison?teacher=' + term).get_data(as_text=True)
        assert html.count('data-trend=') == 2 and 'rowspan="2"' in html
        assert 'HOD Owner1' in html and 'HOD Owner2' in html and 'T70' not in html
        assert '71.0%' in html and '72.0%' in html and '73.0%' not in html
        assert f'/dean/comparison/teacher/{tid}?teacher={term}' in html
    chart = client.get(f'/dean/comparison/teacher/{tid}?teacher=t7').get_data(as_text=True)
    assert chart.count('class="cmpt-chart"') == 2 and 'Owner2' in chart
    assert 'id="subjects"' not in client.get('/dean/comparison?teacher=%20').get_data(as_text=True)
    assert 'data-trend=' not in client.get('/dean/comparison?teacher=CS').get_data(as_text=True)
    pdf = _pdf_text(client.get('/dean/comparison/pdf/all?teacher=t7').data)
    assert 'Dr. Rao' in pdf and 'T70' not in pdf


@pytest.mark.parametrize('role', ['hod', 'dean'])
def test_teacher_download_icon(app, fake_scores, monkeypatch, role):
    import re
    from html import unescape
    from urllib.parse import parse_qs, urlsplit

    module = hod if role == 'hod' else dean
    monkeypatch.setattr(module, f'_{role}_branches', lambda user: [dict(id=1, code='X', name='X')])
    with app.app_context():
        uid = _user(role, 'DOWNLOAD_' + role)
        tid = _user('teacher', 'ONE_' + role)
        other = _user('teacher', 'TWO_' + role)
    rows = [dict(_row(i, code, 81, '2026-09-01', teacher=teacher),
                 teacher_name=name, category='main', phase='phase1')
            for i, (teacher, name, code) in enumerate([
                (tid, 'Dr Alpha', 'CS101'), (tid, 'Dr Alpha', 'CS102'),
                (other, 'Dr Beta', 'CS103')], 1)]
    monkeypatch.setattr('test_comparison.ROWS', rows)
    client = app.test_client()
    with client.session_transaction() as session:
        session['uid'] = uid
    page = client.get(f'/{role}/comparison?academic_year_id=901&category=main').get_data(as_text=True)
    links = re.findall(r'class="cmp-teacher-download" download\s+href="([^"]+)"', page)
    assert len(links) == 2 and 'aria-label="Download PDF for Dr Alpha' in page
    for link, expected, excluded in [(links[0], tid, 'Dr Beta'), (links[1], other, 'Dr Alpha')]:
        url = unescape(link)
        assert urlsplit(url).path == f'/{role}/comparison/pdf/teacher'
        args = parse_qs(urlsplit(url).query)
        assert args['teacher_id'] == [str(expected)]
        assert args['academic_year_id'] == ['901'] and args['category'] == ['main']
        pdf = _pdf_text(client.get(url).data)
        assert excluded not in pdf
        if expected == tid:
            assert 'Dr Alpha' in pdf and 'CS101' in pdf and 'CS102' in pdf
        else:
            assert 'Dr Beta' in pdf and 'CS103' in pdf


def sample_stats(app, monkeypatch):
    from feedback_system import admin
    client, tid = _dean_client(app, monkeypatch, 'GRAPH_DEAN')
    monkeypatch.setattr(dean, '_active_scores', lambda *args, **kw: [dict(teacher_user_id=tid)])
    with app.app_context():
        for subject, first, second in [('Data Structures', 73, 78), ('Database Systems', 86, 82)]:
            for i in range(2):
                db_module.execute(
                    """INSERT INTO historical_scores(program, emp_code, teacher_name, semester, subject, batch, phase1, phase2)
                       VALUES('CSE', 'GRAPH_DEAN_T', 'Dr. Rao', 3, ?, ?, ?, ?)""",
                    (subject, f'{2023+i} batch', first+i*4, second+i*3))
    monkeypatch.setattr(admin, '_current_phase_scores', lambda *args, **kwargs: [
        dict(year='2025-26', subject=subject, semester=3, department='CSE', phase1=first, phase2=second,
             faculty_type='main' if subject == 'Data Structures' else 'lab',
             forms={'phase1': [dict(title='Teaching feedback', score=first, counted=24)]})
        for subject, first, second in [('Data Structures', 85, 92), ('Database Systems', 91, 'No data')]])
    return client, tid


def test_dean_stats_year_graphs(app, monkeypatch):
    client, tid = sample_stats(app, monkeypatch)
    page = client.get(f'/dean/teachers/{tid}/stats')
    assert page.status_code == 200
    graphs = page.get_data(as_text=True)
    assert 'id="ds-subject"' in graphs and 'dean_stats.js' in graphs
    assert 'id="ds-card-1">' in graphs and 'id="ds-card-2" hidden>' in graphs
    assert graphs.count('class="ds-trend"') == 4 and 'View score history' in graphs
    assert graphs.count('class="cmpt-chart"') == 2
    assert graphs.count('Type inferred') == 4
    assert '88.5%' in graphs and 'Single phase' in graphs and 'No score' in graphs
    assert graphs.index('data-role="main"') < graphs.index('data-role="lab"')
    for card in graphs.split('<article class="cmpt-card"')[1:]:
        assert '2025-26' in card and '2024-25' in card and '2023-24' in card
        assert 'Imported' in card and 'Current' in card
        graph = card.split('<div class="cmpt-chart"', 1)[1].split('<details', 1)[0]
        assert graph.index('2023-24') < graph.index('2024-25') < graph.index('2025-26')
        assert graph.count('class="ds-point"') == 3 and 'ds-bar' not in graph
        for kind, expected in [('point', ['older', 'previous', 'current']), ('trend', ['previous', 'current'])]:
            colors = [part.split('"', 1)[0] for part in graph.split(f'class="ds-{kind}" data-recency="')[1:]]
            assert colors == expected
        assert '<td data-recency="current">' in card and '<td data-recency="previous">' in card
        assert '<td data-recency="older">' in card


def test_annual_scores_keep_missing_phases_and_zero():
    from feedback_system.admin import _annual_scores
    points = _annual_scores([
        dict(year='2025-26', phase1=None, phase2=83.9),
        dict(year='2024-25', phase1=0, phase2=100),
        dict(year='2024-25', phase1=60, phase2=None),
    ])['points']
    assert points[0]['phase1'] == 30 and points[0]['overall'] == 65
    assert points[1]['phase1'] is None and points[1]['overall'] == 83.9


def test_dean_type_matching():
    from feedback_system.admin import _subject_role_groups
    def row(subject, role, source):
        return dict(subject=subject, role=role, source=source, year='2025-26')
    entries = [row('Network   Design', role, 'Current') for role in ('second', 'main', 'lab')]
    entries += [row('NETWORK design', 'lab', 'Old data'), row('network design', '', 'Old data')]
    groups = _subject_role_groups(entries)
    assert [(g['role'], len(g['entries'])) for g in groups] == [
        ('main', 1), ('lab', 2), ('second', 1), ('', 1)]
