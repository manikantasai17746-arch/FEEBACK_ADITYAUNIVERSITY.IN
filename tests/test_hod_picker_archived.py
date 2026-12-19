"""HOD Department picker: a department whose semesters are all archived is not offered.

One HOD owns ALPHA (active term) and BETA (term gets archived) plus GAMMA (no timetables).
"""
import os
import re
import tempfile

import pytest

from feedback_system import create_app
from feedback_system import db as db_module
from feedback_system.security import hash_password
from helpers import login

PAGES = ['/hod/feedback/main', '/hod/feedback/lab', '/hod/feedback/second']


@pytest.fixture(scope='module')
def app():
    tmpdir = tempfile.mkdtemp(prefix='ffs-pickarch-')
    return create_app({
        'TESTING': True, 'DATABASE': os.path.join(tmpdir, 'test.db'),
        'DATABASE_URL': None, 'SECRET_KEY': 'test-secret-pick-arch',
        'AUTO_IMPORT': False, 'ADMIN_EMAIL': 'admin@college.edu',
        'ADMIN_PASSWORD': 'admin123', 'REQUIRE_ACCOUNT_SETUP': False,
        'LOGIN_MAX_ATTEMPTS': 50,
    })


@pytest.fixture(scope='module')
def world(app):
    with app.app_context():
        db_module.execute("INSERT INTO academic_years(name, is_active) VALUES('2026-27', 1)")
        ay = db_module.query("SELECT id FROM academic_years", one=True)['id']
        db_module.execute("INSERT INTO semesters(number, label) VALUES(1, 'Semester 1')")
        sem = db_module.query('SELECT id FROM semesters', one=True)['id']
        w = {'ay': ay, 'sem': sem}
        for code in ('ALPHA', 'BETA', 'GAMMA'):
            db_module.execute('INSERT INTO branches(code, name) VALUES(?,?)', (code, code + ' Dept'))
            w[code] = db_module.query('SELECT id FROM branches WHERE code=?', (code,), one=True)['id']
        tt = {}
        for code in ('ALPHA', 'BETA', 'GAMMA'):
            # GAMMA's only timetable is soft-deleted, i.e. it has no timetables in use.
            tt[code] = db_module.insert_id(
                'INSERT INTO timetables(branch_id, semester_id, academic_year_id, code, name, '
                'is_deleted) VALUES(?,?,?,?,?,?)',
                (w[code], sem, ay, code + '-A', code + '-A', 1 if code == 'GAMMA' else 0))
        db_module.execute(
            """INSERT INTO users(role, username, emp_code, name, email, password_hash,
                                 is_active, onboarding_complete)
               VALUES('hod','HODP','HODP','Dr P','hodp@t.edu',?,1,1)""",
            (hash_password('pass12345'),))
        hod = db_module.query("SELECT id FROM users WHERE username='HODP'", one=True)['id']
        for code in ('ALPHA', 'BETA', 'GAMMA'):
            db_module.execute(
                'INSERT INTO hod_allocations(hod_user_id, academic_year_id, branch_id, semester_id, '
                'timetable_id) VALUES(?,?,?,?,?)', (hod, ay, w[code], sem, tt[code]))
        return w


def _archive(app, w, code, on=True):
    with app.app_context():
        db_module.execute('DELETE FROM semester_lifecycle WHERE branch_id=?', (w[code],))
        if on:
            db_module.execute(
                "INSERT INTO semester_lifecycle(academic_year_id, semester_id, branch_id, status) "
                "VALUES(?,?,?,'archived')", (w['ay'], w['sem'], w[code]))


def _get(app, path):
    c = app.test_client()
    assert login(c, '/hod/login', {'emp_code': 'HODP', 'password': 'pass12345'}).status_code == 302
    r = c.get(path)
    assert r.status_code == 200, (path, r.status_code)
    return r.get_data(as_text=True)


def _opts(html):
    m = re.search(r'<select id="hfDeptSel".*?</select>', html, re.S)
    return re.findall(r'<option value="([^"]*)"', m.group(0)) if m else None


@pytest.mark.parametrize('page', PAGES)
def test_archived_department_leaves_picker(app, world, page):
    _archive(app, world, 'BETA', on=False)
    assert _opts(_get(app, page)) == ['', str(world['ALPHA']), str(world['BETA']), str(world['GAMMA'])]
    _archive(app, world, 'BETA')
    # ALPHA (active) and GAMMA (no timetables) stay; BETA goes.
    assert _opts(_get(app, page)) == ['', str(world['ALPHA']), str(world['GAMMA'])]
    _archive(app, world, 'BETA', on=False)


def test_create_page_and_stale_link(app, world):
    _archive(app, world, 'BETA')
    assert str(world['BETA']) not in _opts(_get(app, '/hod/feedback/main/create'))
    html = _get(app, f"/hod/feedback/main?branch_id={world['BETA']}")
    assert 'Department · BETA' in html
    assert 'hfDeptSel' not in html
    create = _get(app, f"/hod/feedback/main/create?branch_id={world['BETA']}")
    assert f'data-branch-id="{world["BETA"]}"' in create
    _archive(app, world, 'BETA', on=False)


def test_all_archived_still_opens_and_picker_hidden(app, world):
    for code in ('ALPHA', 'BETA'):
        _archive(app, world, code)
    html = _get(app, '/hod/feedback/main')            # GAMMA (no timetables) remains
    assert _opts(html) is None                        # one department left: picker hidden
    assert 'No teaching sessions found' in html
    for code in ('ALPHA', 'BETA'):
        _archive(app, world, code, on=False)
