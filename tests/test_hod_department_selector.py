"""HOD overview: the Department selector (synthetic data, no timetable workbook needed).

One HOD owns two departments (CSE and MECH); a third department (EEE) belongs to
someone else.  The selector must list only the HOD's own departments, and the
chosen department must narrow every tab: Recent Forms, Pending submissions,
Teachers by Score Band and Feedback Results.  A department outside the HOD's
scope (hand-edited URL) must never open its data.
"""
import os
import re
import tempfile

import pytest

from feedback_system import create_app
from feedback_system import db as db_module
from feedback_system.security import hash_password
from helpers import login

SCALE = [('Excellent', 5), ('Very Good', 4), ('Good', 3), ('Average', 2), ('Poor', 1)]


@pytest.fixture(scope='module')
def app():
    tmpdir = tempfile.mkdtemp(prefix='ffs-deptsel-')
    yield create_app({
        'TESTING': True, 'DATABASE': os.path.join(tmpdir, 'test.db'),
        'DATABASE_URL': None, 'SECRET_KEY': 'test-secret-dept-selector',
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
                      ('phase2', fid))
    db_module.execute('INSERT INTO form_sessions(form_id, session_id) VALUES(?,?)', (fid, sid))
    qid = db_module.insert_id(
        "INSERT INTO form_questions(form_id, position, text, qtype) VALUES(?,?,?,'rating')",
        (fid, 1, 'Q1'))
    for k, (label, val) in enumerate(SCALE):
        db_module.insert_id(
            'INSERT INTO question_options(question_id, position, label, value) VALUES(?,?,?,?)',
            (qid, k, label, val))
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
            db_module.execute(
                'INSERT INTO dean_hod_releases(branch_id,published_at,legacy_migrated) '
                'VALUES(?,CURRENT_TIMESTAMP,0)',
                (w[code],))
        tt = {}
        for code, br in (('CSE-A', 'CSE'), ('MECH-A', 'MECH'), ('EEE-A', 'EEE')):
            tt[code] = db_module.insert_id(
                'INSERT INTO timetables(branch_id, semester_id, code, name) VALUES(?,?,?,?)',
                (w[br], sem, code, code))
        studs = [_user('student', f'ST{i}') for i in range(3)]
        w['forms'] = {}
        for code, br, tcode in (('TC', 'CSE', 'CSE-A'), ('TM', 'MECH', 'MECH-A'),
                                ('TE', 'EEE', 'EEE-A')):
            tid = _user('teacher', code, f'Teacher {code}')
            w['forms'][br] = _form(w[br], ay, sem, tt[tcode], tid, studs, f'S-{code}')
        w['hod'] = _user('hod', 'HODX', 'Dr. Two Departments')
        for br, t in (('CSE', 'CSE-A'), ('MECH', 'MECH-A')):
            db_module.execute(
                """INSERT INTO hod_allocations(hod_user_id, academic_year_id, branch_id,
                       semester_id, timetable_id) VALUES(?,?,?,?,?)""",
                (w['hod'], ay, w[br], sem, tt[t]))
        # A second HOD with ONE department, to check the single-department selector.
        w['hod1'] = _user('hod', 'HODONE', 'Dr. One Department')
        db_module.execute(
            """INSERT INTO hod_allocations(hod_user_id, academic_year_id, branch_id,
                   semester_id, timetable_id) VALUES(?,?,?,?,?)""",
            (w['hod1'], ay, w['EEE'], sem, tt['EEE-A']))
        return w


def _client(app, code='HODX'):
    c = app.test_client()
    assert login(c, '/hod/login', {'emp_code': code, 'password': 'pass12345'}).status_code == 302
    return c


def _page(client, path):
    r = client.get(path)
    assert r.status_code == 200, (path, r.status_code)
    return r.get_data(as_text=True)


def _selector_options(html):
    """(value, label) of every <option> in the Department selector."""
    block = re.search(r'<select id="deptPick".*?</select>', html, re.S)
    assert block, 'Department selector not on the page'
    return [(v, re.sub(r'\s+', ' ', t).strip())
            for v, t in re.findall(r'<option value="([^"]*)"[^>]*>(.*?)</option>', block.group(0), re.S)]


def test_selector_lists_only_this_hods_departments(app, world):
    html = _page(_client(app), '/hod/')
    opts = _selector_options(html)
    assert [v for v, _ in opts] == ['', str(world['CSE']), str(world['MECH'])]
    assert 'EEE' not in ' '.join(t for _, t in opts)          # someone else's department
    assert opts[0][1] == 'All my departments'


def test_single_department_hod_gets_that_department_only(app, world):
    html = _page(_client(app, 'HODONE'), '/hod/')
    opts = _selector_options(html)
    assert 'id="rfResults" hidden' in html
    assert [v for v, _ in opts] == [str(world['EEE'])]         # no "All" choice with one department
    assert 'selected' in re.search(r'<option value="%d"[^>]*>' % world['EEE'], html).group(0)


def test_recent_forms_follow_the_selected_department(app, world):
    c = _client(app)
    both = _page(c, '/hod/')
    assert 'id="rfResults" hidden' in both
    for prompt in ('Select feedback form', 'Select form name'):
        assert f'<option value="" selected>{prompt}</option>' in both
    assert 'data-all>All feedback forms' in both and 'data-all>All form names' in both
    assert 'S-TC' in both and 'S-TM' in both and 'S-TE' not in both
    cse = _page(c, f"/hod/?branch_id={world['CSE']}")
    assert 'id="rfResults" hidden' in cse
    assert 'S-TC' in cse and 'S-TM' not in cse
    mech = _page(c, f"/hod/?branch_id={world['MECH']}")
    assert 'S-TM' in mech and 'S-TC' not in mech


def test_selection_is_marked_and_banner_counts_follow_it(app, world):
    c = _client(app)
    html = _page(c, f"/hod/?branch_id={world['CSE']}")
    assert re.search(r'<option value="%d"\s+selected' % world['CSE'], html)
    # Banner: forms draft/open/closed = 0 / 1 / 0 for the one department picked.
    assert re.search(r'id="rfTile">\s*0 / 1 / 0', html)
    assert 'S-TM' not in _page(c, '/hod/')
    both = _page(c, '/hod/?branch_id=')
    assert re.search(r'id="rfTile">\s*0 / 2 / 0', both)


def test_other_departments_id_in_the_url_never_opens_its_data(app, world):
    c = _client(app)
    html = _page(c, f"/hod/?branch_id={world['EEE']}")         # not this HOD's department
    assert 'S-TE' not in html                                   # nothing from EEE
    assert 'S-TC' in html and 'S-TM' in html                    # falls back to "all my departments"
    assert _page(c, '/hod/?branch_id=999999').count('S-TC') >= 1


def test_inline_progress_loads_with_the_selected_department(app, world):
    c = _client(app)
    html = _page(c, f"/hod/?branch_id={world['CSE']}")
    assert 'id="sec-pending"' in html and 'name="pg_tt"' in html
    assert 'progress.xlsx' in html and 'students.pdf' not in html
    plain = _page(c, '/hod/')
    assert 'data-src="/hod/pending"' not in plain
    # The old "Feedback Results" tab is now a plain Teacher Reports link, not a lazy panel.
    assert 'data-src="/hod/results' not in html + plain


def test_pending_tab_is_limited_to_the_selected_department(app, world):
    c = _client(app)
    both = _page(c, '/hod/pending')
    assert 'CSE-A' in both and 'MECH-A' in both and 'EEE-A' not in both
    cse = _page(c, f"/hod/pending?branch_id={world['CSE']}")
    assert 'CSE-A' in cse and 'MECH-A' not in cse
    # The Pending tab's own filters keep the department.
    assert re.search(r'<option value="%d" selected>CSE</option>' % world['CSE'], cse)
    assert 'EEE-A' not in _page(c, f"/hod/pending?branch_id={world['EEE']}")


def test_results_tab_is_limited_and_old_branch_box_is_gone(app, world):
    c = _client(app)
    cse = _page(c, f"/hod/results?tab=main&branch_id={world['CSE']}")
    assert 'S-TC' in cse and 'S-TM' not in cse
    assert '<select name="branch_id">' not in cse               # replaced by the overview selector
    assert re.search(r'<input type="hidden" name="branch_id" value="%d">' % world['CSE'], cse)
    assert '<strong>Department:</strong> CSE' in cse
    assert f"branch_id={world['CSE']}" in cse                   # tab links / PDF link keep it
    assert 'S-TE' not in _page(c, f"/hod/results?tab=main&branch_id={world['EEE']}")


def test_score_band_downloads_and_filters_keep_the_department(app, world):
    c = _client(app)
    html = _page(c, f"/hod/?branch_id={world['CSE']}")
    assert f"/hod/performance/bands/download.xlsx?band=all&amp;branch_id={world['CSE']}" in html \
        or re.search(r'/hod/performance/bands/download\.xlsx\?[^"]*branch_id=%d' % world['CSE'], html)
    band_form = re.search(r'<form[^>]*js-band-filter.*?</form>', html, re.S).group()
    assert f'name="branch_id" value="{world["CSE"]}"' in band_form


def test_recent_filters_mirror_overview_before_limit(app, world):
    client = _client(app)
    branch, semester = world['CSE'], world['sem']
    with app.app_context():
        other = db_module.insert_id("INSERT INTO semesters(number,label) VALUES(5,'Semester 5')")
        db_module.executemany("""INSERT INTO feedback_forms(title, branch_id, timetable_id, semester_id)
            SELECT 'Newer semester form', branch_id, timetable_id, ? FROM feedback_forms WHERE id=?""",
            [(other, world['forms']['CSE'])] * 51)
    try:
        assert 'id="rfResults" hidden' in _page(client, f'/hod/?semester_id={semester}')
        page = _page(client, f'/hod/?branch_id={branch}&semester_id={semester}')
        for control, value in [('deptPick', branch), ('recentDepartment', branch),
                               ('semPick', semester), ('recentSemester', semester)]:
            select = re.search(fr'<select id="{control}".*?</select>', page, re.S).group()
            assert f'value="{value}" selected' in select
            assert ('onchange=' in select) == (control in ('deptPick', 'semPick'))
        panel = page.split('id="sec-recent"', 1)[1].split('id="sec-pending"', 1)[0]
        assert 'id="rfApply" aria-controls="rfResults" disabled' in panel
        assert 'id="rfResults" hidden' in panel
        assert 'S-TC' in panel and 'S-TM' not in panel and 'Newer semester form' not in panel
        assert 'Semester 5' in panel and '#sec-recent' in panel
        other_page = _page(client, f'/hod/?branch_id={branch}&semester_id={other}')
        assert 'Newer semester form' in other_page and 'All (50)' in other_page
    finally:
        with app.app_context():
            db_module.execute('DELETE FROM feedback_forms WHERE semester_id=?', (other,))
            db_module.execute('DELETE FROM semesters WHERE id=?', (other,))


def test_recent_filters_leave_overview_unchanged(app, world):
    client = _client(app)
    top, local, sem = world['CSE'], world['MECH'], world['sem']
    url = f'/hod/?branch_id={top}&semester_id={sem}&recent_branch_id={local}&recent_semester_id='
    page = _page(client, url)
    for control, value in [('deptPick', top), ('semPick', sem),
                           ('recentDepartment', top), ('recentSemester', '')]:
        select = re.search(fr'<select id="{control}".*?</select>', page, re.S).group()
        assert f'value="{value}" selected' in select
    panel = page.split('id="sec-recent"', 1)[1].split('id="sec-pending"', 1)[0]
    assert f'name="branch_id" value="{top}"' in panel
    assert f'name="semester_id" value="{sem}"' in panel
    assert 'S-TC' in panel and 'S-TM' not in panel
    assert 'id="rfResults" hidden' in panel
    assert 'S-TE' not in _page(client, f"/hod/?recent_branch_id={world['EEE']}")


def test_recent_fragment_is_scoped_and_excludes_overview(app, world):
    c = _client(app)
    page = _page(c, f"/hod/?panel=recent&recent_branch_id={world['MECH']}")
    assert 'id="recentContent"' in page and 'id="deptPick"' not in page
    assert 'S-TM' in page and 'S-TC' not in page
    assert 'id="rfResults" hidden' in page
    assert 'S-TE' not in _page(c, f"/hod/?panel=recent&recent_branch_id={world['EEE']}")


def test_hod_cards_open_category_builders_without_duplicate_navigation(app, world):
    client = _client(app)
    page = _page(client, f"/hod/?branch_id={world['CSE']}")
    nav = page.split('id="portal-navigation">', 1)[1].split('</nav>', 1)[0]
    assert '/hod/feedback/' not in nav
    assert 'Form Management' not in nav
    legacy = client.get('/hod/forms')
    assert legacy.status_code == 302 and legacy.location.endswith('/hod/#sec-recent')
    for key in ('main', 'second', 'lab'):
        card = page.split(f'class="nb-sheet nb-{key}"', 1)[1].split('class="nb-stamp"', 1)[0]
        path = f"/hod/feedback/{key}/create?branch_id={world['CSE']}"
        assert f'href="{path}">Create Form</a>' in card
        _page(client, path)


def test_actions_follow_overview_department(app, world):
    from helpers import get_csrf
    client = _client(app)
    with app.app_context():
        ids = {code: db_module.insert_id(
            'INSERT INTO improvement_actions(branch_id, title, owner_user_id) VALUES(?,?,?)',
            (world[code], f'Action for {code}', world['hod'])) for code in ('CSE', 'MECH')}
        db_module.get_db().commit()
    _page(client, f"/hod/?branch_id={world['MECH']}")
    page = _page(client, '/hod/actions')
    assert 'Action for MECH' in page and 'Action for CSE' not in page
    for operation in ('start', 'status'):
        response = client.post(f"/hod/actions/{ids['CSE']}/{operation}",
                               data={'_csrf': get_csrf(page), 'status': 'in_progress'})
        assert response.status_code == 403


def test_comparison_department_scope(app, world, monkeypatch):
    from feedback_system import analytics, hod

    scopes = []
    monkeypatch.setattr(analytics, 'build_teacher_profiles',
                        lambda ids, **kw: scopes.append(set(ids)) or [])
    client = _client(app)
    cse, mech = world['CSE'], world['MECH']
    html = _page(client, f'/hod/comparison?branch_id={cse}')
    assert 'id="cmp-department"' in html and 'EEE Dept' not in html
    assert 'CSE Dept' in html and 'MECH Dept' in html
    assert 'value="CSE-A"' in html and 'value="MECH-A"' not in html
    assert client.get('/hod/comparison?timetable=EEE-A').status_code == 400
    assert f'branch_id={cse}' in html and scopes[-1] == {cse}
    _page(client, '/hod/comparison?category=lab')
    assert scopes[-1] == {cse}
    _page(client, f'/hod/comparison?branch_id={mech}')
    assert scopes[-1] == {mech}
    assert client.get(f'/hod/comparison/pdf/all?branch_id={cse}').status_code == 403
    assert client.get(f"/hod/comparison?branch_id={world['EEE']}").status_code == 403
    scopes.clear()
    html = _page(client, '/hod/comparison?branch_id=')
    assert not scopes and 'id="subjects"' not in html
    monkeypatch.setattr(hod.hod_release, 'released_ids', lambda: {cse})
    assert client.get(f'/hod/comparison?branch_id={mech}').status_code == 403
    html = _page(client, '/hod/comparison')
    assert 'MECH Dept' not in html and not scopes
