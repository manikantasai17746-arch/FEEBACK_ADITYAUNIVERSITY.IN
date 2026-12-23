"""HOD form creation is department-only (Main, Lab and Second).

One HOD owns two departments (CSE and MECH); EEE belongs to someone else, whose HOD has
just that one department.  Synthetic data only, no timetable workbook needed.

The Department value is the shared ``?branch_id=`` the HOD overview selector already uses
(hod._selected_branch -> security.pick_department).  These tests cover:
  1. default view shows both departments (list + create screen),
  2. choosing one department limits subjects/sections on both screens,
  3. api_create with sessions from two departments is rejected (Main, Lab, Second),
  4. api_create / api_preview with a session outside the HOD's scope is rejected,
  5. a non-numeric or out-of-scope branch_id is ignored and leaks nothing,
  6. a single-department HOD sees no department block.
"""
import os
import re
import tempfile

import pytest

from feedback_system import create_app
from feedback_system import db as db_module
from feedback_system.security import hash_password
from helpers import get_csrf, login

PW = 'pass12345'

# kind -> (list URL, create URL, sessions API, preview API, create API, id param, ids key)
KINDS = {
    'main': ('/hod/feedback/main', '/hod/feedback/main/create', '/hod/feedback/main/api/sessions',
             '/hod/feedback/main/api/preview', '/hod/feedback/main/api/create',
             'session_id', 'session_ids'),
    'lab': ('/hod/feedback/lab', '/hod/feedback/lab/create', '/hod/feedback/lab/api/sessions',
            '/hod/feedback/lab/api/preview', '/hod/feedback/lab/api/create',
            'session_id', 'session_ids'),
    'second': ('/hod/feedback/second', '/hod/feedback/second/create', '/hod/feedback/second/api/list',
               '/hod/feedback/second/api/preview', '/hod/feedback/second/api/create',
               'assignment_id', 'assignment_ids'),
}


@pytest.fixture(scope='module')
def app():
    tmpdir = tempfile.mkdtemp(prefix='ffs-hoddept-')
    yield create_app({
        'TESTING': True, 'DATABASE': os.path.join(tmpdir, 'test.db'),
        'DATABASE_URL': None, 'SECRET_KEY': 'test-secret-hod-dept',
        'AUTO_IMPORT': False, 'ADMIN_EMAIL': 'admin@college.edu',
        'ADMIN_PASSWORD': 'admin123', 'REQUIRE_ACCOUNT_SETUP': False,
        'LOGIN_MAX_ATTEMPTS': 100,
    })


def _user(role, code, name=None):
    db_module.execute(
        """INSERT INTO users(role, username, emp_code, roll, name, email, password_hash,
                             is_active, onboarding_complete)
           VALUES(?,?,?,?,?,?,?,1,1)""",
        (role, code, code, code if role == 'student' else None, name or code,
         f'{code.lower()}@t.edu', hash_password(PW)))
    return db_module.query('SELECT id FROM users WHERE username=?', (code,), one=True)['id']


@pytest.fixture(scope='module')
def world(app):
    return seed_departments(app)


def seed_departments(app):
    with app.app_context():
        db_module.execute("INSERT INTO academic_years(name, is_active) VALUES('2026-27', 1)")
        ay = db_module.query("SELECT id FROM academic_years WHERE name='2026-27'", one=True)['id']
        db_module.execute("INSERT INTO semesters(number, label) VALUES(3, 'Semester 3')")
        sem = db_module.query('SELECT id FROM semesters WHERE number=3', one=True)['id']
        w = {'ay': ay, 'sem': sem, 'sess': {}, 'sfa': {}}
        for code in ('CSE', 'MECH', 'EEE'):
            db_module.execute('INSERT INTO branches(code, name) VALUES(?,?)', (code, code + ' Dept'))
            w[code] = db_module.query('SELECT id FROM branches WHERE code=?', (code,), one=True)['id']
        studs = [_user('student', f'ST{i}') for i in range(3)]
        tts = {}
        for br in ('CSE', 'MECH', 'EEE'):
            tt = db_module.insert_id(
                'INSERT INTO timetables(branch_id, semester_id, code, name) VALUES(?,?,?,?)',
                (w[br], sem, f'{br}-A', f'{br}-A'))
            tts[br] = tt
            main_t = _user('teacher', f'M{br}', f'Main {br}')
            second_t = _user('teacher', f'S{br}', f'Second {br}')
            sid = db_module.insert_id(
                """INSERT INTO class_sessions(timetable_id, subject_code, subject_name,
                       teacher_user_id, period_no) VALUES(?,?,?,?,?)""",
                (tt, f'S-{br}', f'Subject {br}', main_t, 1))
            w['sess'][br] = sid
            # Lab Available, so the same session also appears in the Lab and Second screens.
            db_module.execute(
                """INSERT INTO teacher_subject_settings
                       (session_id, teacher_user_id, lab_status, lab_available, room)
                   VALUES(?,?,'available',1,'L-1')""", (sid, main_t))
            for stu in studs:
                db_module.execute(
                    'INSERT INTO session_students(session_id, student_user_id) VALUES(?,?)', (sid, stu))
            w['sfa'][br] = db_module.insert_id(
                """INSERT INTO second_faculty_assignments
                       (academic_year_id, semester_id, branch_id, timetable_id, session_id,
                        subject_code, subject_name, main_emp_code, main_teacher_user_id,
                        second_emp_code, second_teacher_user_id, period_no, status, source)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,'confirmed','test')""",
                (ay, sem, w[br], tt, sid, f'S-{br}', f'Subject {br}', f'M{br}', main_t,
                 f'S{br}', second_t, 1))
        # HODX: CSE + MECH.  HODONE: EEE only.
        w['hod'] = _user('hod', 'HODX', 'Dr. Two Departments')
        for br in ('CSE', 'MECH'):
            db_module.execute(
                """INSERT INTO hod_allocations(hod_user_id, academic_year_id, branch_id,
                       semester_id, timetable_id) VALUES(?,?,?,?,?)""",
                (w['hod'], ay, w[br], sem, tts[br]))
        w['hod1'] = _user('hod', 'HODONE', 'Dr. One Department')
        db_module.execute(
            """INSERT INTO hod_allocations(hod_user_id, academic_year_id, branch_id,
                   semester_id, timetable_id) VALUES(?,?,?,?,?)""",
            (w['hod1'], ay, w['EEE'], sem, tts['EEE']))
        return w


def _client(app, code='HODX'):
    c = app.test_client()
    assert login(c, '/hod/login', {'emp_code': code, 'password': PW}).status_code == 302
    return c


def _page(client, path):
    r = client.get(path)
    assert r.status_code == 200, (path, r.status_code)
    return r.get_data(as_text=True)


def _post(client, url, body):
    tok = get_csrf(_page(client, '/hod/'))
    return client.post(url, json=body, headers={'X-CSRF-Token': tok})


def _ids(world, kind, *depts):
    """Ids the API of this kind expects (class_sessions ids, or second-faculty assignment ids)."""
    src = world['sfa'] if kind == 'second' else world['sess']
    return [src[d] for d in depts]


def _subject_codes(data):
    return {sub['subject_code'] for sub in data['subjects']}


def _form_count():
    return db_module.query('SELECT COUNT(*) AS c FROM feedback_forms', one=True)['c']


def _create_body(world, kind, depts, **extra):
    key = KINDS[kind][6]
    return {key: _ids(world, kind, *depts), 'question_set_id': 'shared-phase1',
            'phase': 'phase1', **extra}


# --------------------------------------------------------------------------- #
# 1. Default view: both of the HOD's departments, never someone else's.
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize('kind', list(KINDS))
def test_default_shows_both_departments_on_list_and_create(app, world, kind):
    list_url, create_url, api_url = KINDS[kind][:3]
    c = _client(app)
    html = _page(c, list_url)
    assert 'S-CSE' in html and 'S-MECH' in html and 'S-EEE' not in html
    data = c.get(api_url).get_json()
    assert _subject_codes(data) == {'S-CSE', 'S-MECH'}          # what the create screen loads
    create = _page(c, create_url)
    assert 'id="hfDept"' in create
    opts = re.findall(r'<option value="(\d*)"', re.search(
        r'<select id="hfDeptSel".*?</select>', create, re.S).group(0))
    assert opts == ['', str(world['CSE']), str(world['MECH'])]   # All + own departments only
    assert 'data-branch-id=""' in create                         # nothing picked = All
    assert 'Pick a department, or tick a section and the rest of the form locks to its department.' in create


# --------------------------------------------------------------------------- #
# 2. Choosing one department limits subjects and sections on both screens.
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize('kind', list(KINDS))
def test_choosing_a_department_limits_list_and_create(app, world, kind):
    list_url, create_url, api_url = KINDS[kind][:3]
    c = _client(app)
    for keep, drop in (('CSE', 'MECH'), ('MECH', 'CSE')):
        bid = world[keep]
        html = _page(c, f'{list_url}?branch_id={bid}')
        assert f'S-{keep}' in html and f'S-{drop}' not in html and 'S-EEE' not in html
        assert re.search(r'<option value="%d"\s+data-code="%s"\s+selected' % (bid, keep), html)
        assert f'Forms you create here are for {keep} only.' in html
        assert _subject_codes(c.get(f'{api_url}?branch_id={bid}').get_json()) == {f'S-{keep}'}
        create = _page(c, f'{create_url}?branch_id={bid}')
        assert f'data-branch-id="{bid}"' in create
        assert re.search(r'<option value="%d"\s+data-code="%s"\s+selected' % (bid, keep), create)
        assert f'Forms you create here are for {keep} only.' in create


@pytest.mark.parametrize('kind', list(KINDS))
def test_list_links_open_create_for_that_department(app, world, kind):
    list_url, create_url = KINDS[kind][:2]
    id_param = KINDS[kind][5]
    c = _client(app)
    # Every Select link carries its own section's department, also with "All departments".
    all_html = _page(c, list_url)
    for br in ('CSE', 'MECH'):
        item = _ids(world, kind, br)[0]
        assert f'{create_url}?{id_param}={item}&amp;branch_id={world[br]}' in all_html
    # "Create ... form" with All opens the create page's department selector.
    assert 'class="hf-dept-ask"' not in all_html
    assert f'href="{create_url}"' in all_html
    one = _page(c, f"{list_url}?branch_id={world['CSE']}")
    assert 'class="hf-dept-ask"' not in one
    assert f'href="{create_url}?branch_id={world["CSE"]}"' in one
    # A section picked on the list locks the Create screen to that section's department.
    item = _ids(world, kind, 'MECH')[0]
    create = _page(c, f"{create_url}?{id_param}={item}&branch_id={world['MECH']}")
    assert f'data-preselect="{item}"' in create and f'data-branch-id="{world["MECH"]}"' in create


def test_a_preselected_section_from_another_department_is_ignored(app, world):
    c = _client(app)
    create = _page(c, f"/hod/feedback/main/create?session_id={world['sess']['MECH']}&branch_id={world['CSE']}")
    assert 'data-preselect=""' in create and f'data-branch-id="{world["CSE"]}"' in create


def test_dashboard_links_carry_the_shared_department(app, world):
    c = _client(app)
    html = _page(c, f"/hod/?branch_id={world['CSE']}")
    for kind in ('main', 'second', 'lab'):
        assert f'/hod/feedback/{kind}/create?branch_id={world["CSE"]}' in html
    assert f'branch_id=' not in ''.join(re.findall(r'href="/hod/feedback/main[^"]*"', _page(c, '/hod/?branch_id=')))


# --------------------------------------------------------------------------- #
# 3. One form, one department: enforced on the server (Main, Lab and Second).
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize('kind', list(KINDS))
def test_create_with_two_departments_is_rejected(app, world, kind):
    create_api = KINDS[kind][4]
    c = _client(app)
    with app.app_context():
        before = _form_count()
    for publish in (False, True):
        r = _post(c, create_api, _create_body(world, kind, ('CSE', 'MECH'), publish=publish))
        assert r.status_code == 400, r.get_data(as_text=True)
        body = r.get_json()
        assert body['ok'] is False and 'one department' in body['error']
    # A department was chosen, but the sections are not all in it.
    r = _post(c, create_api, _create_body(world, kind, ('CSE', 'MECH'), branch_id=world['CSE']))
    assert r.status_code == 400 and r.get_json()['ok'] is False
    r = _post(c, create_api, _create_body(world, kind, ('MECH',), branch_id=world['CSE']))
    assert r.status_code == 400 and 'chosen department' in r.get_json()['error']
    with app.app_context():
        assert _form_count() == before                              # nothing was created


@pytest.mark.parametrize('kind', list(KINDS))
def test_preview_with_two_departments_is_rejected(app, world, kind):
    preview, id_param = KINDS[kind][3], KINDS[kind][5]
    c = _client(app)
    q = '&'.join(f'{id_param}={i}' for i in _ids(world, kind, 'CSE', 'MECH'))
    r = c.get(f'{preview}?{q}')
    assert r.status_code == 400 and 'one department' in r.get_json()['error']
    r = c.get(f"{preview}?{id_param}={_ids(world, kind, 'MECH')[0]}&branch_id={world['CSE']}")
    assert r.status_code == 400 and 'chosen department' in r.get_json()['error']


@pytest.mark.parametrize('kind', list(KINDS))
def test_one_department_still_previews(app, world, kind):
    preview, id_param = KINDS[kind][3], KINDS[kind][5]
    c = _client(app)
    for br in ('CSE', 'MECH'):
        r = c.get(f"{preview}?{id_param}={_ids(world, kind, br)[0]}&branch_id={world[br]}")
        assert r.status_code == 200 and r.get_json()['ok'] is True
        assert len(r.get_json()['previews']) == 1


def test_create_inside_one_department_still_works(app, world):
    c = _client(app)
    _page(c, f"/hod/?branch_id={world['MECH']}")
    with app.app_context():
        before = _form_count()
    r = _post(c, '/hod/feedback/main/api/create', _create_body(world, 'main', ('MECH',), branch_id=world['MECH']))
    assert r.status_code == 200, r.get_data(as_text=True)
    assert r.get_json()['ok'] is True and len(r.get_json()['created']) == 1
    with app.app_context():
        assert _form_count() == before + 1
        row = db_module.query('SELECT branch_id FROM feedback_forms ORDER BY id DESC LIMIT 1', one=True)
        assert row['branch_id'] == world['MECH']


# --------------------------------------------------------------------------- #
# 4. Sessions outside the HOD's scope are rejected.
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize('kind', list(KINDS))
def test_out_of_scope_session_is_rejected(app, world, kind):
    preview, create_api, id_param = KINDS[kind][3], KINDS[kind][4], KINDS[kind][5]
    c = _client(app)
    with app.app_context():
        before = _form_count()
    for depts in (('EEE',), ('CSE', 'EEE')):                      # alone, and mixed with an own section
        q = '&'.join(f'{id_param}={i}' for i in _ids(world, kind, *depts))
        r = c.get(f'{preview}?{q}')
        assert r.status_code == 403 and r.get_json()['ok'] is False
        assert 'outside your department scope' in r.get_json()['error']
        r = _post(c, create_api, _create_body(world, kind, depts))
        assert r.status_code == 403 and r.get_json()['ok'] is False
        assert 'outside your department scope' in r.get_json()['error']
    # A forged department id does not make another department's section reachable.
    r = _post(c, create_api, _create_body(world, kind, ('EEE',), branch_id=world['EEE']))
    assert r.status_code == 403
    # An id that does not exist at all is refused too (Second reports it per item, as before).
    r = _post(c, create_api, {KINDS[kind][6]: [999999], 'question_set_id': 'shared-phase1'})
    assert r.status_code in (403, 404, 409) and r.get_json()['ok'] is False
    with app.app_context():
        assert _form_count() == before


# --------------------------------------------------------------------------- #
# 5. A bad ?branch_id= is ignored and leaks nothing.
# --------------------------------------------------------------------------- #
BAD_VALUES = ['abc', '1;DROP TABLE branches', '-1', '0', '1.5', '', '%20', '99999999999999999999', 'None']


@pytest.mark.parametrize('kind', list(KINDS))
def test_bad_or_foreign_branch_id_is_ignored(app, world, kind):
    list_url, create_url, api_url = KINDS[kind][:3]
    c = _client(app)
    for bad in BAD_VALUES + [str(world['EEE'])]:                  # EEE is another HOD's department
        for url in (list_url, create_url):
            html = _page(c, f'{url}?branch_id={bad}')
            assert 'S-EEE' not in html and f'value="{world["EEE"]}"' not in html
            if url == create_url:
                assert 'data-branch-id=""' in html                   # fell back to "All departments"
        data = c.get(f'{api_url}?branch_id={bad}').get_json()
        assert data['ok'] is True
        assert _subject_codes(data) == {'S-CSE', 'S-MECH'}          # same as "All departments"
        assert 'S-EEE' not in c.get(f'{list_url}?branch_id={bad}').get_data(as_text=True)


def test_bad_branch_id_in_a_create_request_is_ignored(app, world):
    c = _client(app)
    for bad in ('abc', world['EEE'], -5, True, [1], {'x': 1}):
        r = _post(c, '/hod/feedback/main/api/create', _create_body(world, 'main', ('CSE', 'MECH'), branch_id=bad))
        assert r.status_code == 400 and 'one department' in r.get_json()['error']   # still one-department rule
        r = _post(c, '/hod/feedback/main/api/create', _create_body(world, 'main', ('EEE',), branch_id=bad))
        assert r.status_code == 403


# --------------------------------------------------------------------------- #
# 6. A single-department HOD sees no department block, and nothing changes.
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize('kind', list(KINDS))
def test_single_department_hod_sees_no_department_block(app, world, kind):
    list_url, create_url, api_url = KINDS[kind][:3]
    id_param = KINDS[kind][5]
    c = _client(app, 'HODONE')
    for url in (list_url, create_url):
        html = _page(c, url)
        assert 'id="hfDept"' not in html and 'hfDeptSel' not in html and 'hf-dept-ask' not in html
    html = _page(c, list_url)
    assert 'S-EEE' in html and 'S-CSE' not in html
    assert 'branch_id=' not in html                                  # same links as before
    assert re.search(r'href="%s"' % re.escape(create_url), html)
    assert _subject_codes(c.get(api_url).get_json()) == {'S-EEE'}
    # The department chosen by hand for a department they do not own changes nothing either.
    assert _subject_codes(c.get(f"{api_url}?branch_id={world['CSE']}").get_json()) == {'S-EEE'}
    item = _ids(world, kind, 'EEE')[0]
    assert f'data-preselect="{item}"' in _page(c, f'{create_url}?{id_param}={item}')


@pytest.mark.parametrize('kind', list(KINDS))
def test_overview_limits_wizard_and_write_without_query(app, world, kind):
    c = _client(app)
    _page(c, f"/hod/?branch_id={world['MECH']}")
    _, create, api, preview, submit, key, _ = KINDS[kind]
    assert f'data-branch-id="{world["MECH"]}"' in _page(c, create)
    assert _subject_codes(c.get(api).get_json()) == {'S-MECH'}
    assert c.get(f"{api}?branch_id={world['CSE']}").status_code == 403
    assert c.get(preview, query_string={key: _ids(world, kind, 'CSE')[0]}).status_code in (400, 403)
    assert _post(c, submit, _create_body(world, kind, ['CSE'])).status_code in (400, 403)


@pytest.mark.parametrize('kind,wrong', [
    ('main', 'shared-lab'), ('lab', 'shared-phase1'), ('second', 'shared-lab'),
    ('lab', 'shared-crt'), ('second', 'shared-crt'),
])
def test_question_sets_match_category_on_load_refresh_and_save(app, world, kind, wrong):
    import json
    from html import unescape
    from feedback_system import services

    client = _client(app)
    _, create, _, _, submit, _, _ = KINDS[kind]
    expected = {
        'main': ['shared-phase1', 'shared-phase2', 'shared-crt'],
        'lab': ['shared-lab'],
        'second': ['shared-phase1', 'shared-phase2'],
    }[kind]
    page = _page(client, create)
    embedded = json.loads(unescape(re.search(r'data-question-sets="([^"]+)"', page)[1]))
    url = unescape(re.search(r'data-api-qsets-list="([^"]+)"', page)[1])
    for sets in (embedded, client.get(url).get_json()['sets']):
        assert [s['id'] for s in sets if s.get('shared')] == expected
        assert sets[0]['id'] == expected[0]
    with app.app_context():
        private, error = services.customise_shared_set(world['hod'], wrong)
        assert not error
    try:
        assert private not in [s['id'] for s in client.get(url).get_json()['sets']]
        for key in (wrong, private):
            body = _create_body(world, kind, ['CSE'], question_set_id=key)
            response = _post(client, submit, body)
            assert response.status_code == 400
            assert 'question set' in response.get_json()['error']
    finally:
        with app.app_context():
            services.reset_shared_set(world['hod'], wrong)


@pytest.mark.parametrize('kind,key', [('lab', 'shared-lab'), ('main', 'shared-crt')])
def test_category_saves_selected_questions(app, world, kind, key):
    from feedback_system import services

    client = _client(app)
    for phase in ('phase1', 'phase2'):
        body = _create_body(world, kind, ['CSE'], question_set_id=key, phase=phase)
        response = _post(client, KINDS[kind][4], body)
        assert response.status_code == 200, response.get_data(as_text=True)
        fid = response.get_json()['created'][0]['form_id']
        with app.app_context():
            expected = next(s for s in services.shared_question_sets() if s['id'] == key)
            rows = db_module.query(
                'SELECT text FROM form_questions WHERE form_id=? ORDER BY position', (fid,))
            assert [row['text'] for row in rows] == [q['text'] for q in expected['questions']]
            if phase == 'phase1':
                db_module.execute("UPDATE feedback_forms SET status='closed' WHERE id=?", (fid,))
