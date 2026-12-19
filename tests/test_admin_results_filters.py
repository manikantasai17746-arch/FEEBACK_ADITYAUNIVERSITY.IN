"""Admin 'Preview & publish results' filters the way the Dean's performance page does."""
import os
import re
import tempfile

import pytest

from feedback_system import create_app
from feedback_system import db as db_module
from feedback_system.security import hash_password

URL = '/admin/results'


@pytest.fixture(scope='module')
def app():
    tmpdir = tempfile.mkdtemp(prefix='ffs-adminres-')
    yield create_app({
        'TESTING': True, 'DATABASE': os.path.join(tmpdir, 'test.db'),
        'DATABASE_URL': None, 'SECRET_KEY': 'test-secret-admin-results',
        'AUTO_IMPORT': False, 'ADMIN_EMAIL': 'admin@college.edu',
        'ADMIN_PASSWORD': 'admin123', 'REQUIRE_ACCOUNT_SETUP': False,
    })


def _user(role, code, school=None):
    return db_module.insert_id(
        """INSERT INTO users(role, username, emp_code, name, email, password_hash,
                             is_active, onboarding_complete, school_code, school_name)
           VALUES(?,?,?,?,?,?,1,1,?,?)""",
        (role, code, code, code, f'{code.lower()}@t.edu', hash_password('pass12345'),
         'S' + code if school else None, school))


@pytest.fixture(scope='module')
def world(app):
    with app.app_context():
        ay = db_module.insert_id("INSERT INTO academic_years(name,is_active) VALUES('2096-2097',1)")
        sem = db_module.insert_id("INSERT INTO semesters(number,label) VALUES(92,'S92')")
        out = {'ay': ay, 'sem': sem}
        _user('admin', 'ADMINT')
        for key, school in (('a', 'School of Computing'), ('b', 'School of Business')):
            branch = db_module.insert_id("INSERT INTO branches(code, name) VALUES(?,?)",
                                         (f'BR{key.upper()}', f'Dept {key.upper()}'))
            tt = db_module.insert_id(
                """INSERT INTO timetables(branch_id,academic_year_id,semester_id,code,name)
                   VALUES(?,?,?,?,?)""", (branch, ay, sem, f'TT{key.upper()}', f'TT{key.upper()}'))
            dean = _user('dean', f'DEAN{key.upper()}', school)
            hod = _user('hod', f'HOD{key.upper()}')
            db_module.execute('INSERT INTO dean_hod_assignments(dean_user_id, hod_user_id) VALUES(?,?)',
                              (dean, hod))
            db_module.execute(
                """INSERT INTO hod_allocations(hod_user_id, academic_year_id, branch_id,
                       semester_id, timetable_id) VALUES(?,?,?,?,?)""", (hod, ay, branch, sem, tt))
            forms = {}
            for cat, phase in (('main', 'phase1'), ('second', 'phase2')):
                forms[cat] = db_module.insert_id(
                    """INSERT INTO feedback_forms(title,academic_year_id,semester_id,branch_id,
                           timetable_id,status,category,phase,snapshot_subject_code)
                       VALUES(?,?,?,?,?,'closed',?,?,?)""",
                    (f'{key}-{cat}', ay, sem, branch, tt, cat, phase, f'SUB{key}{cat}'))
            out[key] = {'branch': branch, 'dean': dean, 'hod': hod, 'forms': forms}
        # insert_id does not commit; execute does, so the last forms are saved too.
        db_module.execute('UPDATE academic_years SET is_active=1 WHERE id=?', (ay,))
    return out


@pytest.fixture()
def admin_client(app, world):
    from helpers import login_as_test_user
    return login_as_test_user(app.test_client(), 'admin', 'ADMINT')


def _ids(page):
    """Form ids ticked-for-publish in the table (published ones have no checkbox, so use rows)."""
    return sorted(int(x) for x in re.findall(r'<td>(\d+)</td>\s*<td class="wrap">', page))


def _opts(page, field):
    sel = re.search(rf'<select[^>]*name="{field}"[^>]*>(.*?)</select>', page, re.S).group(1)
    return re.findall(r'<option value="([^"]*)"', sel), re.findall(r'<option[^>]*>([^<]*)</option>', sel)


def _all(world, **over):
    base = dict(dean_id='all', hod_id='all', branch_id='all', semester_id='all',
                category='all', phase='all')
    base.update(over)
    return base


def test_page_shows_dean_style_filters_and_waits_for_apply(admin_client, world):
    page = admin_client.get(URL).get_data(as_text=True)
    for name in ('dean_id', 'hod_id', 'branch_id', 'semester_id', 'category', 'phase'):
        assert f'name="{name}"' in page
    assert 'data-performance-filters' in page and '>Apply<' in page
    assert 'Select a Dean, HOD, department' in page
    assert 'bulkPublishForm' not in page                 # nothing to publish until Apply


def test_dean_dropdown_shows_the_school_name(admin_client, world):
    values, labels = _opts(admin_client.get(URL).get_data(as_text=True), 'dean_id')
    assert 'DEANA (School of Computing)' in labels
    assert 'DEANB (School of Business)' in labels
    assert 'all' in values and str(world['a']['dean']) in values


def test_all_choices_lists_every_form_and_the_publish_controls(admin_client, world):
    page = admin_client.get(URL, query_string=_all(world)).get_data(as_text=True)
    assert 'bulkPublishForm' in page
    ids = _ids(page)
    for key in 'ab':
        assert set(world[key]['forms'].values()) <= set(ids)


def test_dean_filter_limits_forms_and_hods_and_departments(admin_client, world):
    q = _all(world, dean_id=world['a']['dean'])
    page = admin_client.get(URL, query_string=q).get_data(as_text=True)
    ids = _ids(page)
    assert set(world['a']['forms'].values()) <= set(ids)
    assert not set(world['b']['forms'].values()) & set(ids)
    _, hods = _opts(page, 'hod_id')
    assert 'HODA' in hods and 'HODB' not in hods
    _, depts = _opts(page, 'branch_id')
    assert any('BRA' in d for d in depts) and not any('BRB' in d for d in depts)


def test_hod_faculty_type_and_phase_narrow_the_rows(admin_client, world):
    a = world['a']
    only_hod = _ids(admin_client.get(URL, query_string=_all(world, hod_id=a['hod'])).get_data(as_text=True))
    assert set(a['forms'].values()) <= set(only_hod) and not set(world['b']['forms'].values()) & set(only_hod)
    second = _ids(admin_client.get(URL, query_string=_all(world, category='second')).get_data(as_text=True))
    assert a['forms']['second'] in second and a['forms']['main'] not in second
    ph1 = _ids(admin_client.get(URL, query_string=_all(world, phase='phase1')).get_data(as_text=True))
    assert a['forms']['main'] in ph1 and a['forms']['second'] not in ph1


def test_unknown_or_stale_values_do_not_count_as_a_choice(admin_client, world):
    q = _all(world, dean_id=999999)
    page = admin_client.get(URL, query_string=q).get_data(as_text=True)
    assert 'bulkPublishForm' not in page and 'Select a Dean, HOD, department' in page


def test_bulk_publish_returns_to_the_same_filtered_view(admin_client, world):
    q = _all(world, dean_id=world['a']['dean'])
    page = admin_client.get(URL, query_string=q).get_data(as_text=True)
    nxt = re.search(r'name="next" value="(/admin/results\?[^"]*)"', page).group(1)
    token = re.search(r'name="_csrf" value="([^"]+)"', page).group(1)
    r = admin_client.post('/admin/results/publish-selected',
                          data={'_csrf': token, 'next': nxt, 'skip_zero': '1'})
    assert r.status_code == 302 and r.headers['Location'].endswith(nxt)
    for evil in ('https://evil.example/x', '//evil.example', '/admin/results\\x', '/other'):
        r = admin_client.post('/admin/results/publish-selected', data={'_csrf': token, 'next': evil})
        assert r.status_code == 302 and r.headers['Location'].endswith(URL)
