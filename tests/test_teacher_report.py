"""Per-teacher report: scoring on both scales, PDF content, access codes, scope."""
import io
import os
import tempfile

import pytest

from feedback_system import create_app, hod, scoring, services, teacher_report
from feedback_system import db
from feedback_system.security import hash_password

from helpers import token_from

OLD = [('Excellent', 5), ('Very Good', 4), ('Good', 3), ('Average', 2), ('Poor', 1)]
NEW = list(scoring.FIVE_POINT_SCALE)


@pytest.fixture()
def app():
    tmp = tempfile.mkdtemp(prefix='ffs-report-')
    return create_app({
        'TESTING': True, 'DATABASE': os.path.join(tmp, 'test.db'), 'DATABASE_URL': None,
        'SECRET_KEY': 'test-secret-report', 'AUTO_IMPORT': False,
        'ADMIN_EMAIL': 'admin@college.edu', 'ADMIN_PASSWORD': 'admin123',
        'REQUIRE_ACCOUNT_SETUP': False, 'LOGIN_MAX_ATTEMPTS': 3,
    })


def _insert(sql, args):
    db.execute(sql, args)
    table = sql.split()[2].split('(')[0]
    return db.query(f'SELECT MAX(rowid) AS i FROM {table}', one=True)['i']


def _user(role, emp):
    return _insert("""INSERT INTO users(role, username, emp_code, name, password_hash,
                      is_active, onboarding_complete) VALUES(?,?,?,?,?,1,1)""",
                   (role, emp, emp, f'Name {emp}', hash_password('pass12345')))


def _form(branch, teacher, category, scale, picks, comment=None, status='closed',
          subject='Maths'):
    """One form for one class; ``picks`` is one rating label per respondent."""
    sem = db.query('SELECT id FROM semesters WHERE number=1', one=True)
    sem = sem['id'] if sem else _insert(
        'INSERT INTO semesters(number, label) VALUES(?,?)', (1, 'Semester 1'))
    n = db.query('SELECT COUNT(*) AS c FROM feedback_forms', one=True)['c']
    tt = _insert('INSERT INTO timetables(branch_id, semester_id, code, name) VALUES(?,?,?,?)',
                 (branch, sem, f'BCA-T{n}', f'T{n}'))
    cs = _insert("""INSERT INTO class_sessions(timetable_id, subject_code, subject_name,
                     teacher_user_id) VALUES(?,?,?,?)""", (tt, f'S{n}', subject, teacher))
    fid = _insert("""INSERT INTO feedback_forms(title, branch_id, semester_id, status,
                      session_id, category, subject_name, phase) VALUES(?,?,?,?,?,?,?,?)""",
                  (f'F{n}', branch, sem, status, cs, category, subject, 'phase1'))
    db.execute('INSERT INTO form_sessions(form_id, session_id) VALUES(?,?)', (fid, cs))
    if status == 'closed':
        db.execute(
            """INSERT INTO result_publications(form_id, session_id, is_published, published_at)
               VALUES(?,?,1,'2026-01-01')""", (fid, cs))
    qid = _insert("""INSERT INTO form_questions(form_id, text, qtype, position)
                      VALUES(?,?,'rating',0)""", (fid, f'Question of {category}'))
    options = {label: _insert(
        'INSERT INTO question_options(question_id, label, value, position) VALUES(?,?,?,?)',
        (qid, label, value, i)) for i, (label, value) in enumerate(scale)}
    tq = _insert("""INSERT INTO form_questions(form_id, text, qtype, position)
                     VALUES(?,'Suggestions','text',1)""", (fid,))
    for i, label in enumerate(picks):
        student = _user('student', f'ROLL{n}X{i}')
        sub = _insert("""INSERT INTO submissions(form_id, session_id, student_user_id)
                          VALUES(?,?,?)""", (fid, cs, student))
        db.execute('INSERT INTO answers(submission_id, question_id, option_id) VALUES(?,?,?)',
                   (sub, qid, options[label]))
        if comment and i == 0:
            db.execute('INSERT INTO answers(submission_id, question_id, text_value) '
                       'VALUES(?,?,?)', (sub, tq, comment))
    return fid


@pytest.fixture()
def data(app):
    with app.app_context():
        a = _insert('INSERT INTO branches(code, name) VALUES(?,?)', ('AAA', 'A'))
        b = _insert('INSERT INTO branches(code, name) VALUES(?,?)', ('BBB', 'B'))
        for branch_id in (a, b):
            db.execute(
                """INSERT INTO dean_hod_phase_releases(branch_id, phase, published_at)
                   VALUES(?, 'phase1', '2026-01-01')""", (branch_id,))
        t = _user('teacher', 'E100')
        other = _user('teacher', 'E200')
        _form(a, t, 'main', NEW, ['Excellent', 'Good', 'Below average'], 'Nice classes')
        _form(a, t, 'lab', OLD, ['Very Good', 'Good'], 'More lab time')
        _form(a, t, 'main', NEW, [], subject='Empty subject')
        _form(a, t, 'main', NEW, ['Poor'], status='open', subject='OpenSubject')
        _form(b, t, 'main', NEW, ['Good'], subject='OtherDeptSubject')
        _form(a, other, 'main', NEW, ['Poor'], subject='ColleagueSubject')
        h = _user('hod', 'H1')
    return {'a': a, 'b': b, 't': t, 'other': other, 'hod': h}


def _text(pdf):
    pdfplumber = pytest.importorskip('pdfplumber')
    with pdfplumber.open(io.BytesIO(pdf)) as doc:
        return '\n'.join(page.extract_text() or '' for page in doc.pages)


def test_scores_use_the_expected_weight_by_position_on_each_scale(app):
    expected = {'old': [1.0, 0.75, 0.5, 0.375, 0.25],   # existing forms: unchanged
                'new': [1.0, 0.8, 0.6, 0.4, 0.2]}       # new forms: 5-4-3-2-1 points
    for name, scale in (('old', OLD), ('new', NEW)):
        question = {'new_scale': scoring.is_new_scale([{'label': l} for l, _ in scale])}
        shares = [scoring._answer_share(dict(question, label=l, value=v), 5) for l, v in scale]
        assert shares == pytest.approx(expected[name])


def test_report_numbers_match_the_app(app, data):
    with app.app_context():
        entries = teacher_report.report_entries(data['t'], [data['a']])
        first = next(e for e in entries if e['subject'] == 'Maths' and e['students'] == 3)
        columns, rows = first['tables'][0]
        assert columns == ('Excellent', 'Good', 'Average', 'Below average', 'Poor')
        assert rows[0]['counts'] == [1, 1, 0, 1, 0]
        assert rows[0]['percent'] == pytest.approx(73.33)       # (100 + 80 + 40) / 3
        assert first['average'] == pytest.approx(73.33)
        assert first['section'].startswith('I SEM_Phase-I_BCA-T')
        empty = next(e for e in entries if e['subject'] == 'Empty subject')
        assert empty['students'] == 0 and empty['average'] is None


def test_pdf_has_all_categories_but_no_students_open_or_other_teachers(app, data):
    from pypdf import PdfReader

    with app.app_context():
        entries = teacher_report.report_entries(data['t'], [data['a']])
        reports = [{'name': 'Name E100', 'emp_code': 'E100', 'entries': entries}]
        for summary in (False, True):
            pdf = teacher_report.build_pdf(reports, with_average=summary)
            pages = PdfReader(io.BytesIO(pdf)).pages
            text = ' '.join(' '.join(page.extract_text() for page in pages).split())
            # Category headings appear on the summary, questions on the detail pages.
            if summary:
                assert 'Theory Faculty Feedback' in text and 'Lab Faculty Feedback' in text
            for wanted in ('Question of main', 'Question of lab', 'Nice classes',
                           'More lab time', 'No responses', 'Very Good'):
                assert wanted in text
            for unwanted in ('ROLL', 'OpenSubject', 'OtherDeptSubject', 'ColleagueSubject', 'DIV/0'):
                assert unwanted not in text


def _open_link(app, on=True):
    """The HOD's switch for every department (the link is OFF until an HOD enables it)."""
    with app.app_context():
        ids = [r['id'] for r in db.query('SELECT id FROM branches')]
        teacher_report.set_download_enabled(ids, on)
        teacher_report.set_pending_enabled(ids, on)


def _post(app, emp, code):
    _open_link(app)
    client = app.test_client()
    token = token_from(client, '/teacher-report')
    return client.post('/teacher-report',
                       data={'_csrf': token, 'emp_code': emp, 'access_code': code})


def test_public_download_needs_the_right_code(app, data):
    with app.app_context():
        code = teacher_report.access_code(data['t'], 'E100', [data['a']])
    good = _post(app, 'e100', code.lower())
    assert good.status_code == 200 and good.mimetype == 'application/pdf'
    assert good.headers['Cache-Control'] == 'no-store'
    # A code issued for department A never opens department B's feedback.
    text = _text(good.data)
    assert 'Maths' in text and 'OtherDeptSubject' not in text
    wrong = _post(app, 'E100', 'AAAAA-AAAAA')
    unknown = _post(app, 'NOPE', code)
    borrowed = _post(app, 'E200', code)
    assert {wrong.status_code, unknown.status_code, borrowed.status_code} == {403}
    message = 'Emp ID or access code is not correct'
    assert all(message in r.get_data(as_text=True) for r in (wrong, unknown, borrowed))


def test_public_download_is_rate_limited_and_needs_csrf(app, data):
    for _ in range(3):
        assert _post(app, 'E100', 'AAAAA-AAAAA').status_code == 403
    with app.app_context():
        code = teacher_report.access_code(data['t'], 'E100', [data['a']])
    assert _post(app, 'E100', code).status_code == 429
    assert app.test_client().post('/teacher-report',
                                  data={'emp_code': 'E100'}).status_code == 400


def test_hod_downloads_only_their_department(app, data, monkeypatch):
    monkeypatch.setattr(hod, '_hod_branches',
                        lambda user: [{'id': data['b'], 'code': 'BBB', 'name': 'B'}])
    client = app.test_client()
    with client.session_transaction() as session:
        session['uid'] = data['hod']
        session['role'] = 'hod'
    page = client.get('/hod/teacher-reports').get_data(as_text=True)
    assert 'Name E100' in page and 'Name E200' not in page
    one = _text(client.get(f"/hod/teacher-reports/{data['t']}.pdf").data)
    assert 'OtherDeptSubject' in one and 'Maths' not in one and 'Access code' not in one
    assert client.get(f"/hod/teacher-reports/{data['other']}.pdf").status_code == 404
    assert f"/hod/teacher-reports/{data['t']}/average.pdf" in page
    shown = client.get(f"/hod/teacher-reports/{data['t']}/average.pdf?view=1")
    assert shown.status_code == 200 and shown.headers['Content-Disposition'].startswith('inline')
    saved = client.get(f"/hod/teacher-reports/{data['t']}/average.pdf")
    assert saved.headers['Content-Disposition'].startswith('attachment')
    assert 'Overall Average' in _text(saved.data)
    assert client.get(f"/hod/teacher-reports/{data['other']}/average.pdf").status_code == 404
    assert '/hod/teacher-reports/all-averages.pdf' in page
    averages = client.get('/hod/teacher-reports/all-averages.pdf')
    assert averages.status_code == 200 and 'Overall Average' in _text(averages.data)
    assert app.test_client().get('/hod/teacher-reports/all-averages.pdf').status_code != 200
    assert '/hod/teacher-reports/all-with-average.pdf' in page
    combined = client.get('/hod/teacher-reports/all-with-average.pdf')
    text = _text(combined.data)
    assert combined.status_code == 200 and 'Overall Average' in text and 'Department' in text
    assert app.test_client().get('/hod/teacher-reports/all-with-average.pdf').status_code != 200
    everyone = client.get('/hod/teacher-reports/all.pdf')
    assert 'Overall Average' not in _text(everyone.data)
    assert 'ColleagueSubject' not in _text(everyone.data)
    assert app.test_client().get('/hod/teacher-reports/all.pdf').status_code != 200


def test_old_saved_question_sets_offer_the_new_names(app):
    old = [{'label': l, 'value': v} for l, v in OLD]
    assert services._current_scale(old) == scoring.five_point_options()
    custom = [{'label': 'Yes', 'value': 2}, {'label': 'No', 'value': 1}]
    assert services._current_scale(custom) == custom


def test_second_faculty_feedback_goes_to_the_second_teacher_only(app, data):
    with app.app_context():
        fid = _form(data['a'], data['other'], 'second', NEW, ['Good'], 'Helpful in lab',
                    subject='AssistSubject')
        session_id = db.query('SELECT session_id FROM feedback_forms WHERE id=?',
                              (fid,), one=True)['session_id']
        sfa = _insert("""INSERT INTO second_faculty_assignments(branch_id, session_id,
                          subject_code, second_emp_code, second_teacher_user_id, status)
                          VALUES(?,?,'S','E100',?,'confirmed')""",
                      (data['a'], session_id, data['t']))
        db.execute('UPDATE feedback_forms SET second_faculty_assignment_id=? WHERE id=?',
                   (sfa, fid))
        mine = teacher_report.report_entries(data['t'], [data['a']])
        theirs = teacher_report.report_entries(data['other'], [data['a']])
        categories = [e['category'] for e in mine]
    assert 'AssistSubject Lab' in [e['subject'] for e in mine]
    assert 'AssistSubject Lab' not in [e['subject'] for e in theirs]
    # One document, in the order Main, Second, Lab.
    assert list(dict.fromkeys(categories)) == [
        'Theory Faculty Feedback', 'Second Faculty Feedback', 'Lab Faculty Feedback']


def test_student_form_shows_marks_for_the_new_scale(app):
    from flask import render_template_string
    source = open(os.path.join(app.template_folder, 'student_form.html'),
                  encoding='utf-8').read()
    start = source.index('{# Rating / single choice')
    block = source[start:source.index('</label>', start)] + '</label>{% endfor %}'
    options = [{'id': i, 'label': l, 'value': v} for i, (l, v) in enumerate(NEW)]
    with app.test_request_context():
        html = render_template_string(
            '<div>' + block, saved='',
            q={'id': 1, 'text': 'Q', 'is_required': True, 'options': options})
    import re
    assert re.findall(r'\((\d) marks?\)', html) == ['5', '4', '3', '2', '1']


def test_public_link_is_closed_until_the_hod_allows_it(app, data):
    with app.app_context():
        code = teacher_report.access_code(data['t'], 'E100', [data['a']])
    client = app.test_client()
    assert client.get('/teacher-report').status_code == 403           # off by default
    assert 'not open' in client.get('/teacher-report').get_data(as_text=True)
    _open_link(app)
    assert client.get('/teacher-report').status_code == 200
    assert _post(app, 'E100', code).mimetype == 'application/pdf'
    _open_link(app, False)                                            # HOD switches it off
    closed = app.test_client().post('/teacher-report', data={'emp_code': 'E100', 'access_code': code})
    assert closed.status_code in (400, 403)
    assert app.test_client().get('/teacher-report').status_code == 403


def test_switching_off_one_department_only_stops_that_department(app, data):
    with app.app_context():
        teacher_report.set_download_enabled([data['b']], True)         # only B is on
        code = teacher_report.access_code(data['t'], 'E100', [data['a']])
    client = app.test_client()
    token = token_from(client, '/teacher-report')
    r = client.post('/teacher-report', data={'_csrf': token, 'emp_code': 'E100', 'access_code': code})
    assert r.status_code == 403 and 'not open' in r.get_data(as_text=True)   # A is off


def test_hod_switch_turns_the_public_link_on_and_off(app, data, monkeypatch):
    monkeypatch.setattr(hod, '_hod_branches',
                        lambda user: [{'id': data['a'], 'code': 'AAA', 'name': 'A'}])
    client = app.test_client()
    with client.session_transaction() as session:
        session['uid'] = data['hod']
        session['role'] = 'hod'
    page = client.get('/hod/teacher-reports').get_data(as_text=True)
    assert 'Allow teacher downloads' in page
    token = token_from(client, '/hod/teacher-reports')
    client.post('/hod/teacher-reports/access', data={'_csrf': token, 'enabled': '1'})
    assert 'Stop teacher downloads' in client.get('/hod/teacher-reports').get_data(as_text=True)
    assert app.test_client().get('/teacher-report').status_code == 200
    client.post('/hod/teacher-reports/access', data={'_csrf': token, 'enabled': '0'})
    assert app.test_client().get('/teacher-report').status_code == 403


def test_one_access_code_opens_both_the_report_and_the_pending_page(app, data):
    with app.app_context():
        code = teacher_report.teacher_code(data['t'], 'E100', [data['a']])
        assert code == teacher_report.permanent_code(data['t'])      # one stored code
        legacy = teacher_report.pending_code(data['t'], 'E100')
    _open_link(app)
    assert _post(app, 'E100', code).mimetype == 'application/pdf'          # report page
    client = app.test_client()
    token = token_from(client, '/teacher-pending')
    for good in (code, legacy):                                            # pending page
        ok = client.post('/teacher-pending', data={'_csrf': token, 'emp_code': 'E100', 'access_code': good})
        assert ok.status_code == 200 and 'Pending students' in ok.get_data(as_text=True)
    bad = client.post('/teacher-pending', data={'_csrf': token, 'emp_code': 'E100', 'access_code': 'AAAAA-AAAAA'})
    assert bad.status_code == 403


def test_hod_switch_also_closes_the_pending_page(app, data):
    with app.app_context():
        code = teacher_report.teacher_code(data['t'], 'E100', [data['a']])
    assert app.test_client().get('/teacher-pending').status_code == 403     # off by default
    _open_link(app)
    client = app.test_client()
    assert client.get('/teacher-pending').status_code == 200
    _open_link(app, False)
    token_client = app.test_client()
    assert token_client.get('/teacher-pending').status_code == 403
    assert 'not open' in token_client.get('/teacher-pending').get_data(as_text=True)
    # only an unrelated department switched on: right code still refused
    with app.app_context():
        c_branch = db.execute("INSERT INTO branches(code, name) VALUES('CCC','C')") and \
            db.query("SELECT id FROM branches WHERE code='CCC'", one=True)['id']
        teacher_report.set_download_enabled([c_branch], True)
    c2 = app.test_client()
    tok = token_from(c2, '/teacher-pending')
    r = c2.post('/teacher-pending', data={'_csrf': tok, 'emp_code': 'E100', 'access_code': code})
    assert r.status_code == 403 and 'not open' in r.get_data(as_text=True)


def test_hod_report_list_and_pending_slips_print_the_same_code(app, data, monkeypatch):
    monkeypatch.setattr(hod, '_hod_branches', lambda user: [{'id': data['a'], 'code': 'AAA', 'name': 'A'}])
    monkeypatch.setattr(services, 'pending_by_teacher', lambda fid: [{
        'teacher_user_id': data['t'], 'emp_code': 'E100', 'teacher_name': 'Name E100',
        'subjects': ['OpenSubject'], 'pending': 1}])
    with app.test_request_context():
        reports = {t['emp_code']: t['access_code'] for t in hod._report_teachers({'id': data['hod']})}
        slips = {t['emp_code']: t['code'] for t in hod._access_code_teachers({'id': data['hod']})}
        expected = teacher_report.teacher_code(data['t'], 'E100', [data['a']])
    assert reports['E100'] == expected
    assert slips['E100'] == expected          # the open form gives E100 a slip


# --------------------------------------------------------------------------- #
# Report type filter (Main / Second / Lab) on the three "all teachers" downloads
# --------------------------------------------------------------------------- #
def _pdf_text(pdf):
    from pypdf import PdfReader
    text = '\n'.join(page.extract_text() or '' for page in PdfReader(io.BytesIO(pdf)).pages)
    return ' '.join(text.split())      # table cells wrap: compare on single spaces


def _hod_client(app, data, monkeypatch):
    monkeypatch.setattr(hod, '_hod_branches',
                        lambda user: [{'id': data['a'], 'code': 'AAA', 'name': 'A'}])
    client = app.test_client()
    with client.session_transaction() as session:
        session['uid'] = data['hod']
        session['role'] = 'hod'
    return client


ALL_THREE = ('all.pdf', 'all-averages.pdf', 'all-with-average.pdf')


@pytest.mark.parametrize('route', ALL_THREE)
def test_type_filter_keeps_only_the_ticked_types(app, data, monkeypatch, route):
    client = _hod_client(app, data, monkeypatch)
    url = f'/hod/teacher-reports/{route}'
    lab = client.get(url + '?filtered=1&types=lab')
    assert lab.status_code == 200 and lab.mimetype == 'application/pdf'
    lab_text = _pdf_text(lab.data)
    assert 'Maths Lab' in lab_text
    assert 'Name E200' not in lab_text            # colleague has Main forms only
    assert 'lab' in lab.headers['Content-Disposition']

    main = _pdf_text(client.get(url + '?filtered=1&types=main').data)
    assert 'Maths' in main and 'Maths Lab' not in main
    assert 'Name E200' in main

    both = _pdf_text(client.get(url + '?filtered=1&types=main&types=lab').data)
    assert 'Maths' in both and 'Maths Lab' in both

    plain = _pdf_text(client.get(url).data)       # old links: no filter = everything
    assert 'Maths' in plain and 'Maths Lab' in plain


def test_type_filter_overall_average_counts_only_ticked_types(app, data, monkeypatch):
    client = _hod_client(app, data, monkeypatch)
    with app.app_context():
        entries = teacher_report.report_entries(data['t'], [data['a']])
        lab = [e for e in entries if e['category'] == 'Lab Faculty Feedback']
        main = [e for e in entries if e['category'] == 'Theory Faculty Feedback']
        expect_lab = teacher_report.overall_average(lab)
        expect_all = teacher_report.overall_average(entries)
    assert expect_lab != expect_all and main
    text = _pdf_text(client.get(
        '/hod/teacher-reports/all-averages.pdf?filtered=1&types=lab').data)
    assert f'{expect_lab:.2f}%' in text and f'{expect_all:.2f}%' not in text


@pytest.mark.parametrize('route', ALL_THREE)
def test_type_filter_with_nothing_to_download_goes_back_with_a_message(
        app, data, monkeypatch, route):
    client = _hod_client(app, data, monkeypatch)
    url = f'/hod/teacher-reports/{route}'
    for query in ('?filtered=1', '?filtered=1&types=second', '?filtered=1&types=bogus'):
        r = client.get(url + query)
        assert r.status_code == 302 and r.headers['Location'].endswith('/hod/teacher-reports')
    page = client.get('/hod/teacher-reports').get_data(as_text=True)
    assert 'Tick at least one' in page or 'No closed' in page


def test_filter_form_is_on_the_page_above_the_three_buttons(app, data, monkeypatch):
    page = _hod_client(app, data, monkeypatch).get('/hod/teacher-reports').get_data(as_text=True)
    for value in ('main', 'second', 'lab'):
        assert f'name="types" value="{value}"' in page
    for route in ALL_THREE:
        assert f'/hod/teacher-reports/{route}' in page
    assert page.index('name="types" value="lab"') < page.index('all-averages.pdf')
    assert 'data-no-loader' in page     # a download must not leave the loading screen stuck


COMMENTS_URL = '/hod/teacher-reports/all-comments.pdf'


def test_comments_pdf_lists_written_comments_only_and_respects_the_filter(
        app, data, monkeypatch):
    client = _hod_client(app, data, monkeypatch)
    everything = client.get(COMMENTS_URL)
    assert everything.status_code == 200 and everything.mimetype == 'application/pdf'
    text = _text(everything.data)
    for wanted in ('Written Comments', 'Maths', 'Nice classes', 'More lab time'):
        assert wanted in text
    # No scores or tables, no forms without comments, no other teachers, no students.
    for unwanted in ('Faculty Name', 'Percentage', 'No. of Students', 'Empty subject', 'Name E200',
                     'OpenSubject', 'OtherDeptSubject', 'ROLL'):
        assert unwanted not in text

    lab = _text(client.get(COMMENTS_URL + '?filtered=1&types=lab').data)
    assert 'More lab time' in lab and 'Nice classes' not in lab
    assert 'Lab Faculty Feedback' in lab
    main = _text(client.get(COMMENTS_URL + '?filtered=1&types=main').data)
    assert 'Nice classes' in main and 'More lab time' not in main


def test_comments_pdf_with_nothing_to_download_goes_back_with_a_message(
        app, data, monkeypatch):
    client = _hod_client(app, data, monkeypatch)
    for query in ('?filtered=1', '?filtered=1&types=second'):
        r = client.get(COMMENTS_URL + query)
        assert r.status_code == 302 and r.headers['Location'].endswith('/hod/teacher-reports')
    assert app.test_client().get(COMMENTS_URL).status_code != 200


def test_hod_report_list_hides_management_suggestion_downloads(app, data, monkeypatch):
    response = _hod_client(app, data, monkeypatch).get('/hod/teacher-reports')
    assert response.status_code == 200
    page = response.get_data(as_text=True)
    assert 'Suggestions to Management' not in page
    assert 'Download comments only (PDF)' not in page
    assert COMMENTS_URL not in page
    assert 'suggestions-preview' not in page
    assert 'suggestions.xlsx' not in page
    assert 'suggestions_excel_picker.js' not in page


# --------------------------------------------------------------------------- #
# Phase filter (Phase 1 / Phase 2)
# --------------------------------------------------------------------------- #
def _add_phase2_form(app, data):
    """A closed Phase 2 Main form for the teacher, on its own subject."""
    with app.app_context():
        fid = _form(data['a'], data['t'], 'main', NEW, ['Good'], 'Phase two note',
                    subject='PhaseTwoSubject')
        db.execute("UPDATE feedback_forms SET phase='phase2' WHERE id=?", (fid,))
        db.execute(
            """INSERT INTO dean_hod_phase_releases(branch_id, phase, published_at)
               VALUES(?, 'phase2', '2026-01-01')
               ON CONFLICT(branch_id, phase) DO NOTHING""", (data['a'],))
    return fid


@pytest.mark.parametrize('route', ALL_THREE)
def test_phase_filter_keeps_only_the_ticked_phase(app, data, monkeypatch, route):
    _add_phase2_form(app, data)
    client = _hod_client(app, data, monkeypatch)
    url = f'/hod/teacher-reports/{route}'
    base = '?filtered=1&phase_filtered=1&types=main&types=lab'

    p2 = client.get(url + base + '&phases=phase2')
    assert p2.status_code == 200 and p2.mimetype == 'application/pdf'
    assert 'phase2' in p2.headers['Content-Disposition']
    if route == 'all.pdf':
        text = _pdf_text(p2.data)
        assert 'PhaseTwoSubject' in text and 'Maths' not in text

    p1 = client.get(url + base + '&phases=phase1')
    assert 'phase1' in p1.headers['Content-Disposition']
    if route == 'all.pdf':
        text = _pdf_text(p1.data)
        assert 'Maths' in text and 'PhaseTwoSubject' not in text

    both = client.get(url + base + '&phases=phase1&phases=phase2')   # no restriction
    assert 'phase' not in both.headers['Content-Disposition']
    if route == 'all.pdf':
        text = _pdf_text(both.data)
        assert 'Maths' in text and 'PhaseTwoSubject' in text


def test_phase_filter_with_no_phase_ticked_goes_back_with_a_message(app, data, monkeypatch):
    client = _hod_client(app, data, monkeypatch)
    r = client.get('/hod/teacher-reports/all.pdf?filtered=1&phase_filtered=1&types=main')
    assert r.status_code == 302 and r.headers['Location'].endswith('/hod/teacher-reports')
    assert 'Tick at least one of Phase 1 or Phase 2' in client.get(
        '/hod/teacher-reports').get_data(as_text=True)


def test_phase_filter_with_no_matching_forms_goes_back(app, data, monkeypatch):
    client = _hod_client(app, data, monkeypatch)          # fixture has Phase 1 forms only
    r = client.get('/hod/teacher-reports/all.pdf'
                   '?filtered=1&phase_filtered=1&types=main&phases=phase2')
    assert r.status_code == 302
    assert 'Phase 2' in client.get('/hod/teacher-reports').get_data(as_text=True)


def test_phase_filter_applies_to_the_suggestions_excel(app, data, monkeypatch):
    _add_phase2_form(app, data)
    client = _hod_client(app, data, monkeypatch)
    base = '?filtered=1&phase_filtered=1&types=main&types=lab'
    p2 = client.get('/hod/teacher-reports/suggestions-preview' + base + '&phases=phase2')
    p1 = client.get('/hod/teacher-reports/suggestions-preview' + base + '&phases=phase1')
    assert p2.status_code == 200 and 'Phase two note' in p2.get_data(as_text=True)
    assert 'Phase two note' not in p1.get_data(as_text=True)
    assert 'Nice classes' in p1.get_data(as_text=True)


def test_filter_form_has_the_phase_chips(app, data, monkeypatch):
    page = _hod_client(app, data, monkeypatch).get('/hod/teacher-reports').get_data(as_text=True)
    for value in ('phase1', 'phase2'):
        assert f'name="phases" value="{value}"' in page
    assert 'name="phase_filtered"' in page


# --- Excel versions of the three "all teachers" downloads ------------------- #
ALL_THREE_XLSX = ('all.xlsx', 'all-averages.xlsx', 'all-with-average.xlsx')


def _cells(response):
    from io import BytesIO
    from openpyxl import load_workbook
    wb = load_workbook(BytesIO(response.data))
    return wb, [str(c.value) for ws in wb for row in ws.iter_rows() for c in row if c.value is not None]


@pytest.mark.parametrize('route', ALL_THREE_XLSX)
def test_excel_downloads_open_and_stay_in_the_department(app, data, monkeypatch, route):
    client = _hod_client(app, data, monkeypatch)
    response = client.get(f'/hod/teacher-reports/{route}')
    assert response.status_code == 200
    assert response.mimetype == 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    assert '.xlsx' in response.headers['Content-Disposition']
    _wb, text = _cells(response)
    joined = ' | '.join(text)
    assert 'E100' in joined and 'E200' in joined
    assert 'OtherDeptSubject' not in joined and 'OpenSubject' not in joined


def test_excel_all_averages_has_an_overall_average_row(app, data, monkeypatch):
    client = _hod_client(app, data, monkeypatch)
    wb, text = _cells(client.get('/hod/teacher-reports/all-averages.xlsx'))
    assert wb.sheetnames == ['Overall averages']
    assert 'Overall Average' in text and 'Students' in text


def test_excel_with_average_puts_the_summary_first_then_one_sheet_per_teacher(app, data, monkeypatch):
    client = _hod_client(app, data, monkeypatch)
    wb, text = _cells(client.get('/hod/teacher-reports/all-with-average.xlsx'))
    assert wb.sheetnames[0] == 'Overall averages'
    assert {'E100', 'E200'} <= set(wb.sheetnames)
    assert 'Nice classes' in ' '.join(text) or any('Nice classes' in t for t in text)


def test_excel_all_teachers_has_one_sheet_per_teacher(app, data, monkeypatch):
    client = _hod_client(app, data, monkeypatch)
    wb, text = _cells(client.get('/hod/teacher-reports/all.xlsx'))
    assert set(wb.sheetnames) == {'E100', 'E200'}
    assert any(t.startswith('Faculty Name') for t in text) and 'No. of Students' in text


def test_excel_follows_the_type_filter_and_needs_a_tick(app, data, monkeypatch):
    client = _hod_client(app, data, monkeypatch)
    _wb, text = _cells(client.get('/hod/teacher-reports/all.xlsx?filtered=1&phase_filtered=1&phases=phase1&types=lab'))
    assert any('Lab' in t for t in text)
    assert not any(t == 'ColleagueSubject' for t in text)          # a main-only teacher drops out
    nothing = client.get('/hod/teacher-reports/all.xlsx?filtered=1&phase_filtered=1&phases=phase1')
    assert nothing.status_code == 302


def test_excel_downloads_need_a_signed_in_hod(app, data):
    for route in ALL_THREE_XLSX:
        assert app.test_client().get(f'/hod/teacher-reports/{route}').status_code != 200


def test_excel_text_is_never_a_formula():
    from feedback_system import teacher_report_excel as tre
    from io import BytesIO
    from openpyxl import load_workbook
    entry = {'department': 'D', 'category': 'Theory Faculty', 'subject': '=1+1', 'section': 's',
             'tables': [(('Good',), [{'text': '=SUM(A1)', 'counts': [2], 'percent': 80.0}])],
             'students': 2, 'average': 80.0, 'comments': ['=HYPERLINK("http://x","y")']}
    report = {'name': '=cmd', 'emp_code': 'E1', 'entries': [entry]}
    wb = load_workbook(BytesIO(tre.build_reports_xlsx([report], with_average=True)))
    for ws in wb:
        for row in ws.iter_rows():
            for cell in row:
                assert cell.data_type != 'f', (ws.title, cell.coordinate)


@pytest.mark.parametrize('how', ['manual', 'deadline'])
def test_pending_link_switches_off_when_the_last_open_form_closes(app, data, how):
    with app.app_context():
        db.execute("UPDATE feedback_forms SET status='closed' WHERE branch_id=?", (data['a'],))
        ids = [r['id'] for r in db.query(
            'SELECT id FROM feedback_forms WHERE branch_id=? ORDER BY id LIMIT 2', (data['a'],))]
        for fid in ids:
            db.execute("UPDATE feedback_forms SET status='open', deadline_at=NULL WHERE id=?", (fid,))
        teacher_report.set_pending_enabled([data['a']], True)
        teacher_report.set_download_enabled([data['a']], True)

        def close(fid):
            if how == 'manual':
                services.set_form_status(fid, 'closed')
            else:
                db.execute("UPDATE feedback_forms SET deadline_at='2000-01-01T00:00:00' WHERE id=?", (fid,))
                services.close_expired_forms(force=True)

        close(ids[0])
        assert data['a'] in teacher_report.pending_enabled_branch_ids()      # one form still open
        close(ids[1])
        assert data['a'] not in teacher_report.pending_enabled_branch_ids()
        teacher_report.set_pending_enabled([data['a']], True)       # HOD can allow again
        assert data['a'] in teacher_report.pending_enabled_branch_ids()
        assert data['a'] in teacher_report.enabled_branch_ids()      # report link untouched


@pytest.mark.parametrize('phase,stays_on', [('phase1', False), ('phase2', False), (None, True)])
def test_new_phase_form_switches_the_report_link_off(app, data, phase, stays_on):
    with app.app_context():
        teacher_report.set_download_enabled([data['a'], data['b']], True)
        old = db.query('SELECT * FROM feedback_forms WHERE branch_id=? LIMIT 1', (data['a'],), one=True)
        payload = {k: old[k] for k in ('academic_year_id', 'semester_id', 'branch_id',
                                       'timetable_id', 'session_id')}
        payload.update(title='New form', phase=phase)
        services.save_form(payload, [], None)
        enabled = teacher_report.enabled_branch_ids()
        assert (data['a'] in enabled) is stays_on
        assert data['b'] in enabled                      # other department untouched
