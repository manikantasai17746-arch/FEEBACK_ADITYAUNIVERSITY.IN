"""HOD Overview: the Department-wise Feedback Progress chart (synthetic data).

The HOD owns CSE and MECH; EEE belongs to nobody in this test.  The chart must
count each student once per department however many forms they are eligible for,
ignore submissions from students who were not eligible, follow the HOD's own
departments and filters, and never show student identities.
"""
import os
import tempfile

import pytest

from feedback_system import create_app
from feedback_system import db as db_module
from feedback_system import hod
from feedback_system.security import hash_password
from helpers import login


@pytest.fixture(scope='module')
def app():
    tmpdir = tempfile.mkdtemp(prefix='ffs-hodprogress-')
    yield create_app({
        'TESTING': True, 'DATABASE': os.path.join(tmpdir, 'test.db'),
        'DATABASE_URL': None, 'SECRET_KEY': 'test-secret-hod-progress',
        'AUTO_IMPORT': False, 'ADMIN_EMAIL': 'admin@college.edu',
        'ADMIN_PASSWORD': 'admin123', 'REQUIRE_ACCOUNT_SETUP': False,
        'LOGIN_MAX_ATTEMPTS': 50,
    })


def _user(role, code, name=None):
    db_module.execute(
        """INSERT INTO users(role, username, emp_code, roll, name, email, password_hash,
                             is_active, onboarding_complete)
           VALUES(?,?,?,?,?,?,?,1,1)""",
        (role, code, code, code if role == 'student' else None, name or code,
         f'{code.lower()}@t.edu', hash_password('pass12345')))
    return db_module.query('SELECT id FROM users WHERE username=?', (code,), one=True)['id']


def _form(branch, ay, sem, tt, teacher, students, subj, status='open'):
    sid = db_module.insert_id(
        """INSERT INTO class_sessions(timetable_id, subject_code, subject_name,
               teacher_user_id, period_no) VALUES(?,?,?,?,?)""",
        (tt, subj, f'Subject {subj}', teacher, 1))
    fid = db_module.insert_id(
        """INSERT INTO feedback_forms(title, academic_year_id, semester_id, branch_id,
               timetable_id, session_id, status, snapshot_subject_code, snapshot_subject_name,
               category) VALUES(?,?,?,?,?,?, ?, ?, ?, 'main')""",
        (f'Form {subj}', ay, sem, branch, tt, sid, status, subj, f'Subject {subj}'))
    db_module.execute('UPDATE feedback_forms SET phase=? WHERE id=?',
                      ('phase1' if subj == 'C2' else 'phase2', fid))
    db_module.execute('INSERT INTO form_sessions(form_id, session_id) VALUES(?,?)', (fid, sid))
    for stu in students:
        db_module.execute(
            'INSERT INTO session_students(session_id, student_user_id) VALUES(?,?)', (sid, stu))
    return fid


@pytest.fixture(scope='module')
def world(app):
    with app.app_context():
        db_module.execute("INSERT INTO academic_years(name, is_active) VALUES('2026-27', 1)")
        ay = db_module.query("SELECT id FROM academic_years WHERE name='2026-27'", one=True)['id']
        db_module.execute("INSERT INTO semesters(number, label) VALUES(3, 'Semester 3')")
        sem = db_module.query('SELECT id FROM semesters WHERE number=3', one=True)['id']
        w = {'ay': ay, 'sem': sem}
        for code in ('CSE', 'MECH', 'EEE'):
            db_module.execute('INSERT INTO branches(code, name) VALUES(?,?)', (code, code + ' Dept'))
            w[code] = db_module.query('SELECT id FROM branches WHERE code=?', (code,), one=True)['id']
        tt = {}
        for code, br in (('CSE-A', 'CSE'), ('MECH-A', 'MECH'), ('EEE-A', 'EEE')):
            tt[code] = db_module.insert_id(
                'INSERT INTO timetables(branch_id, semester_id, code, name) VALUES(?,?,?,?)',
                (w[br], sem, code, code))
        cse = [_user('student', f'CS{i}') for i in range(3)]
        mech = [_user('student', f'ME{i}') for i in range(2)]
        eee = [_user('student', 'EE0')]
        outsider = _user('student', 'OUT0')             # in no session: never eligible
        t1, t2, t3 = (_user('teacher', c) for c in ('TCH1', 'TCH2', 'TCH3'))
        # CSE: two forms, the same 3 students in both.
        w['cse_f1'] = _form(w['CSE'], ay, sem, tt['CSE-A'], t1, cse, 'C1')
        w['cse_f2'] = _form(w['CSE'], ay, sem, tt['CSE-A'], t1, cse, 'C2')
        w['mech_f1'] = _form(w['MECH'], ay, sem, tt['MECH-A'], t2, mech, 'M1')
        w['eee_f1'] = _form(w['EEE'], ay, sem, tt['EEE-A'], t3, eee, 'E1')
        # CS0 submits both CSE forms, CS1 submits one; the outsider "submits" CSE form 1.
        for fid, stu in ((w['cse_f1'], cse[0]), (w['cse_f2'], cse[0]),
                         (w['cse_f1'], cse[1]), (w['cse_f1'], outsider)):
            db_module.execute(
                'INSERT INTO submissions(form_id, student_user_id) VALUES(?,?)', (fid, stu))
        w['hod'] = _user('hod', 'HODP', 'Dr. Progress')
        for br, t in (('CSE', 'CSE-A'), ('MECH', 'MECH-A')):
            db_module.execute(
                """INSERT INTO hod_allocations(hod_user_id, academic_year_id, branch_id,
                       semester_id, timetable_id) VALUES(?,?,?,?,?)""",
                (w['hod'], ay, w[br], sem, tt[t]))
        return w


def _hod_user(app, w):
    with app.app_context():
        return db_module.query('SELECT * FROM users WHERE id=?', (w['hod'],), one=True)


def _branches(app, w, *codes):
    with app.app_context():
        return [dict(id=w[c], code=c, name=c + ' Dept') for c in codes]


def _by_label(progress):
    return {r['label']: r for r in progress['rows']}


def test_each_student_counted_once_and_outsiders_ignored(app, world):
    with app.app_context():
        user = db_module.query('SELECT * FROM users WHERE id=?', (world['hod'],), one=True)
        p = hod._department_progress(user, _branches(app, world, 'CSE', 'MECH'), None, None)
        rows = _by_label(p)
        assert set(rows) == {'CSE', 'MECH'}             # EEE is not this HOD's department
        assert (rows['CSE']['eligible'], rows['CSE']['submitted'], rows['CSE']['pending']) == (3, 2, 1)
        assert (rows['MECH']['eligible'], rows['MECH']['submitted'], rows['MECH']['pending']) == (2, 0, 2)


def test_each_department_has_submission_percentage(app, world):
    with app.test_request_context():
        p = hod._department_progress(_hod_user(app, world), _branches(app, world, 'CSE', 'MECH'), None, None)
    assert p['chart']
    for c in p['chart']:
        assert c['pct'] == round(100.0 * c['submitted'] / c['eligible'], 1)


def test_form_filter_narrows_the_bar(app, world):
    with app.app_context():
        user = db_module.query('SELECT * FROM users WHERE id=?', (world['hod'],), one=True)
        p = hod._department_progress(user, _branches(app, world, 'CSE', 'MECH'),
                                     None, world['cse_f2'])
        rows = _by_label(p)
        assert set(rows) == {'CSE'}
        assert (rows['CSE']['eligible'], rows['CSE']['submitted']) == (3, 1)   # only CS0 on form 2
        assert p['phase'] == 'phase1'


def test_stale_form_selection_is_dropped(app, world):
    with app.app_context():
        user = db_module.query('SELECT * FROM users WHERE id=?', (world['hod'],), one=True)
        p = hod._department_progress(user, _branches(app, world, 'CSE'), None,
                                     world['eee_f1'])      # another department's form
        assert p['phase'] == 'phase2'
        assert set(_by_label(p)) == {'CSE'}


def test_empty_when_filters_match_nothing(app, world):
    with app.app_context():
        user = db_module.query('SELECT * FROM users WHERE id=?', (world['hod'],), one=True)
        p = hod._department_progress(user, _branches(app, world, 'CSE'), 999999, None)
        assert p['rows'] == [] and p['chart'] == []


def test_overview_page_shows_chart_without_student_identities(app, world):
    c = app.test_client()
    assert login(c, '/hod/login', {'emp_code': 'HODP', 'password': 'pass12345'}).status_code == 302
    for path in ('/hod/', '/hod/pending'):
        for missing in ('branch_id', 'pg_sem', 'pg_tt', 'pg_phase'):
            params = dict(branch_id='all', pg_sem='all', pg_tt='all', pg_phase='phase2')
            del params[missing]
            page = c.get(path, query_string=params).text
            assert 'class="pg-chart"' in page and 'class="pg-legend"' in page
            assert 'students.pdf' not in page and 'progress.xlsx' in page
    assert c.get('/hod/pending/progress.xlsx').status_code == 200
    assert c.get('/hod/pending/progress.xlsx?pg_phase=invalid').status_code == 404
    for path in ('students.pdf', 'students.xlsx'):
        for role in ('hod', 'dean'):
            assert c.get(f'/{role}/pending/{path}').status_code == 403
    r = c.get('/hod/?branch_id=all&pg_sem=all&pg_tt=all&pg_phase=phase2')
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert 'Department-wise Feedback Progress' in html
    assert 'title="CSE: 3 eligible, 2 submitted, 1 pending"' in html
    assert 'title="MECH: 2 eligible, 0 submitted, 2 pending"' in html
    assert 'EEE:' not in html
    for roll in ('CS0', 'CS1', 'ME0', 'OUT0'):          # no respondent identity anywhere in the chart
        assert roll not in html
    # Department selector narrows the chart too; a hand-edited foreign department opens nothing.
    one = c.get(f"/hod/?branch_id={world['MECH']}&pg_sem=all&pg_tt=all&pg_phase=phase2").get_data(as_text=True)
    assert 'title="MECH:' in one and 'title="CSE:' not in one
    foreign = c.get(f"/hod/?branch_id={world['EEE']}").get_data(as_text=True)
    assert 'title="EEE:' not in foreign


def test_pending_chart_and_download(app, world):
    from io import BytesIO
    from openpyxl import load_workbook
    c = app.test_client()
    url = '/hod/pending/progress.xlsx'
    assert c.get(url).status_code != 200
    login(c, '/hod/login', {'emp_code': 'HODP', 'password': 'pass12345'})
    with app.app_context():
        tid = db_module.query("SELECT id FROM timetables WHERE code='CSE-A'", one=True)['id']
    query = f"?branch_id=all&pg_tt={tid}&pg_sem={world['sem']}&pg_phase=phase1"
    html = c.get('/hod/pending' + query).get_data(as_text=True)
    assert 'CSE: 3 eligible, 1 submitted, 2 pending' in html
    assert 'MECH:' not in html and 'pd-row' not in html and 'EEE-A' not in html
    book = load_workbook(BytesIO(c.get(url + query).data))
    assert book.active['A1'].value == 'III SEMESTER'
    assert book.active['B2'].value == 'CSE-A'
    assert list(book.active.values)[2][1:] == ('Submitted', 'Total Students', 'Remaining', 'Submitted %')
    assert list(book.active.values)[3] == ('CSE', 1, 3, 2, 33.333)
    assert book.sheetnames == ['Progress']
    assert c.get(url + '?pg_tt=999999').status_code == 404


def test_multi_timetable_form_respects_allocations(app, world, monkeypatch):
    with app.app_context():
        con = db_module.get_db()
        user = db_module.query('SELECT * FROM users WHERE id=?', (world['hod'],), one=True)
        branches = _branches(app, world, 'CSE')
        fid = world['cse_f1']
        original = con.execute('SELECT timetable_id FROM feedback_forms WHERE id=?', (fid,)).fetchone()[0]
        con.execute('SAVEPOINT multi_tt')
        try:
            second = con.execute(
                "INSERT INTO timetables(branch_id,semester_id,code,name) VALUES(?,?,'B','B')",
                (world['CSE'], world['sem'])).lastrowid
            session = con.execute(
                """INSERT INTO class_sessions(timetable_id,subject_code,subject_name,teacher_user_id,period_no)
                   SELECT ?,subject_code,subject_name,teacher_user_id,2 FROM class_sessions
                   WHERE timetable_id=? LIMIT 1""", (second, original)).lastrowid
            con.execute('UPDATE feedback_forms SET timetable_id=NULL WHERE id=?', (fid,))
            con.execute('INSERT INTO form_sessions(form_id,session_id) VALUES(?,?)', (fid, session))
            con.execute("""INSERT INTO session_students(session_id,student_user_id)
                           SELECT ?,id FROM users WHERE username IN ('CS0','CS2')""", (session,))
            restricted = hod._department_progress(user, branches, None, fid, second)
            assert not restricted['chart'] and second not in restricted['timetables']
            monkeypatch.setattr(hod, 'scoped_timetable_ids', lambda _: [original, second])
            compare = hod._department_progress(user, branches, None, fid, 'compare')
            assert _by_label(compare)['CSE · B']['pending'] == 1
            groups = {}
            combined = hod._department_progress(user, branches, None, fid, pending_groups=groups)
            assert _by_label(combined)['CSE']['eligible'] == 3
            from feedback_system.dean import _pending_report
            with app.test_request_context('/dean/pending/students?group=CSE'):
                preview = _pending_report(combined, groups, export='preview')
                assert [b['section'] for b in preview['blocks']] == ['B', 'CSE-A']
                assert all('CS2' in b['rolls'] and 'CS0' not in b['rolls'] for b in preview['blocks'])
        finally:
            con.execute('ROLLBACK TO multi_tt')
            con.execute('RELEASE multi_tt')


@pytest.fixture(scope='module')
def dean_account(app, world):
    with app.app_context():
        uid = _user('dean', 'DEANPROG')
        for code in ('CSE', 'MECH'):
            db_module.execute('INSERT INTO user_department_scopes(user_id,branch_id) VALUES(?,?)',
                              (uid, world[code]))
    return 'DEANPROG'


def test_pending_roll_downloads(app, world, dean_account):
    from io import BytesIO
    from openpyxl import load_workbook
    c = app.test_client()
    base = '/dean/pending/students.xlsx'
    assert c.get(base).status_code != 200
    login(c, '/dean/login', {'emp_code': dean_account, 'password': 'pass12345'})
    html = c.get('/dean/?branch_id=all&pg_sem=all&pg_tt=compare&pg_phase=phase2').get_data(as_text=True)
    assert html.index('class="pg-chart"') < html.index('#pending-students') < html.index('progress.xlsx')
    labels = html.split('class="pg-xl"')[1].split('</div>')[0]
    assert labels.count('>Pending Students</a>') == 2
    assert 'aria-label="Pending Students for CSE · CSE-A"' in labels
    assert html.count('students.pdf') == 1
    assert 'CS2' not in html and 'ME0' not in html

    def rows(**args):
        params = dict(branch_id='all', pg_sem='all', pg_tt='all', pg_phase='phase2')
        response = c.get(base, query_string={**params, **args})
        assert response.status_code == 200 and 'no-store' in response.headers['Cache-Control']
        return list(load_workbook(BytesIO(response.data)).active.values)[1:]

    assert rows(pg_tt='compare', group='CSE · CSE-A') == [('CSE', 3, 'CSE-A', 'Phase 2', 'CS2')]
    assert [row[-1] for row in rows(pg_tt='compare')] == ['CS2', 'ME0', 'ME1']
    assert [row[-1] for row in rows(branch_id=world['CSE'], pg_phase='phase1')] == ['CS1', 'CS2']
    for args in ({'branch_id': world['EEE']}, {'group': 'EEE'}, {'pg_tt': 9999}):
        params = dict(branch_id='all', pg_sem='all', pg_tt='all', pg_phase='phase2')
        assert c.get(base, query_string={**params, **args}).status_code == 404


def test_section_pending_pdf(app, world, dean_account):
    from io import BytesIO
    from pypdf import PdfReader
    c = app.test_client()
    url = '/dean/pending/students.pdf'
    assert c.get(url).status_code != 200
    login(c, '/dean/login', {'emp_code': dean_account, 'password': 'pass12345'})
    assert 'All phases' in PdfReader(BytesIO(c.get(url).data)).pages[0].extract_text()
    params = dict(branch_id='all', pg_sem='all', pg_tt='all', pg_phase='phase2')
    response = c.get(url, query_string=params)
    assert response.mimetype == 'application/pdf'
    assert 'no-store' in response.headers['Cache-Control']
    pages = [page.extract_text() for page in PdfReader(BytesIO(response.data)).pages]
    assert len(pages) == 2
    assert 'CSE-A' in pages[0] and 'CS2' in pages[0] and 'ME0' not in pages[0]
    assert 'MECH-A' in pages[1] and 'ME0' in pages[1] and 'CS2' not in pages[1]
    for word in ('Faculty', 'Subject', 'Generated', 'Sent by', 'Note for students', 'CS0', 'EE0'):
        assert word not in ''.join(pages)
    single = c.get(url, query_string={**params, 'pg_tt': 'compare', 'group': 'CSE · CSE-A', 'pg_phase': 'phase1'})
    page, = PdfReader(BytesIO(single.data)).pages
    assert 'CS1' in page.extract_text() and 'Phase 1' in page.extract_text()
    assert c.get(url, query_string={'branch_id': world['EEE']}).status_code == 404


def test_dean_progress_is_scoped_with_pending_downloads(app, world, dean_account):
    from io import BytesIO
    from openpyxl import load_workbook
    c = app.test_client()
    assert login(c, '/dean/login', {'emp_code': 'DEANPROG', 'password': 'pass12345'}).status_code == 302
    page = c.get('/dean/?pg_tt=compare').text
    chart = page.split('id="progress"')[1].split('id="pending-students"')[0]
    assert 'CSE · CSE-A: 3 eligible, 2 submitted, 1 pending' in chart
    assert 'MECH · MECH-A' in chart and 'EEE-A' not in chart
    assert 'Pending Students' in chart and '/hod/pending' not in page
    assert chart.count('<a ') == 4 and '/dean/progress.xlsx?' in chart
    for path in ('students.xlsx', 'students.pdf'):
        assert c.get('/hod/pending/' + path).status_code == 403
    url = '/dean/progress.xlsx'
    assert c.get(url, query_string={'branch_id': world['EEE']}).status_code == 404
    response = c.get(url, query_string={'branch_id': world['CSE'], 'pg_phase': 'phase1'})
    book = load_workbook(BytesIO(response.data))
    assert list(book.active.values)[2][1:] == ('Submitted', 'Total Students', 'Remaining', 'Submitted %')
    assert list(book.active.values)[3] == ('CSE', 1, 3, 2, 33.333)
    assert book.sheetnames == ['Progress']


def test_two_timetable_progress_headers():
    from openpyxl import load_workbook
    from feedback_system.progress_excel import workbook
    book = load_workbook(workbook([(1, 'BCA', 'Time Table-1', 33, 53),
                                   (1, 'BCA', 'Time Table-2', 19, 40)]))
    rows = list(book.active.values)
    assert rows[1][1] == 'Time Table-1' and rows[1][5] == 'Time Table-2'
    assert rows[2][1:5] == rows[2][5:9] == ('Submitted', 'Total Students', 'Remaining', 'Submitted %')
    assert rows[3] == ('BCA', 33, 53, 20, 62.264, 19, 40, 21, 47.5)
    assert book.sheetnames == ['Progress']


def test_dean_pending_preview(app, world, dean_account):
    from html import unescape
    import re
    url = '/dean/pending/students'
    client = app.test_client()
    assert client.get(url).status_code != 200
    login(client, '/hod/login', {'emp_code': 'HODP', 'password': 'pass12345'})
    assert client.get(url).status_code == 403
    client = app.test_client()
    login(client, '/dean/login', {'emp_code': dean_account, 'password': 'pass12345'})
    assert client.get(url + '?group=CSE').status_code == 302
    assert client.get('/dean/?group=EEE').status_code == 404
    chart = client.get('/dean/?pg_tt=compare&pg_phase=phase1').text
    link = re.search(r'aria-label="Pending Students for CSE · CSE-A"\s+href="([^"]+)"', chart)
    target = unescape(link.group(1))
    assert target.startswith('/dean/?') and target.endswith('#pending-students')
    response = client.get(target)
    assert 'no-store' in response.headers['Cache-Control']
    assert 'id="progress"' in response.text and '<li>CS1</li>' in response.text
    response = client.get(target, headers={'X-Pending-Panel': '1'})
    assert response.status_code == 200 and 'no-store' in response.headers['Cache-Control']
    preview = response.text
    assert '<dialog id="pending-students"' in chart and 'method="dialog" class="pending-close" data-no-loader' in chart
    assert 'data-close-pending' in chart and 'Quick Actions' not in preview
    assert 'class="pending-content"' in preview
    assert 'CS1' in preview and 'CS2' in preview and 'ME0' not in preview
    for ext in ('pdf', 'xlsx'):
        href = re.search(r'href="(/dean/pending/students[.]' + ext + r'[?][^"]+)"', preview)
        target = unescape(href.group(1))
        assert 'pg_phase=phase1' in target and 'group=CSE' in target
        assert client.get(target).status_code == 200


def test_hod_all_phases_keeps_counts_and_exports_separate(app, world):
    from html import unescape
    import re
    client = app.test_client()
    login(client, '/hod/login', {'emp_code': 'HODP', 'password': 'pass12345'})
    for path in ('/hod/', '/hod/pending'):
        page = client.get(path).text
        assert page.count('class="pg-chart"') == 2
        first, second = page.split('<h3>Phase 1</h3>')[1].split('<h3>Phase 2</h3>')
        assert 'CSE: 3 eligible, 1 submitted, 2 pending' in first
        assert 'CSE: 3 eligible, 2 submitted, 1 pending' in second
        for n, panel in enumerate((first, second), 1):
            link = unescape(re.search(r'href="([^"]*progress.xlsx[^"]*)"', panel)[1])
            assert f'pg_phase=phase{n}' in link
            result = client.get(link)
            assert result.status_code == 200
            assert f'phase{n}.xlsx' in result.headers['Content-Disposition']
            assert client.get(path + f'?pg_phase=phase{n}').text.count('class="pg-chart"') == 1
        mech = client.get(path, query_string={'branch_id': world['MECH']}).text
        assert mech.count('class="pg-chart"') == 1 and 'class="pg-empty"' in mech
        if path == '/hod/':
            # The overview department now persists when opening Pending.
            assert client.get('/hod/pending').text.count('class="pg-chart"') == 1
            client.get('/hod/?branch_id=')


def test_dean_shortcuts_open_existing_pages(app, world, dean_account):
    import re
    from flask import url_for
    client = app.test_client()
    login(client, '/dean/login', {'emp_code': dean_account, 'password': 'pass12345'})
    page = client.get('/dean/').text
    assert page.count('Quick Actions') == 1
    assert 'class="dd-qa"' not in page
    assert page.index('Quick Actions') < page.index('class="dd-shortcuts"')
    assert 'HOD Publication Monitoring' not in page
    cards = page.split('class="dd-shortcuts"')[1].split('</nav>')[0]
    links = re.findall(r'href="([^"]+)"', cards)
    with app.test_request_context():
        assert links == [url_for('dean.' + name) for name in
                         ('performance', 'teacher_reports', 'publication', 'student_complaints')]
    for link in links:
        assert client.get(link).status_code == 200, link
