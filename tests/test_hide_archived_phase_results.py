"""Archived semesters: HOD and Dean never see their Phase 1 / Phase 2 results (data stays stored)."""
import os
import tempfile

import pytest

from feedback_system import create_app
from feedback_system import db as db_module
from feedback_system.security import hash_password


@pytest.fixture(scope='module')
def app():
    tmpdir = tempfile.mkdtemp(prefix='ffs-hidearch-')
    yield create_app({
        'TESTING': True, 'DATABASE': os.path.join(tmpdir, 'test.db'),
        'DATABASE_URL': None, 'SECRET_KEY': 'test-secret-hide-archived',
        'AUTO_IMPORT': False, 'ADMIN_EMAIL': 'admin@college.edu',
        'ADMIN_PASSWORD': 'admin123', 'REQUIRE_ACCOUNT_SETUP': False,
    })


def _user(role, code):
    return db_module.insert_id(
        """INSERT INTO users(role, username, emp_code, name, email, password_hash,
                             is_active, onboarding_complete)
           VALUES(?,?,?,?,?,?,1,1)""",
        (role, code, code, code, f'{code.lower()}@t.edu', hash_password('pass12345')))


@pytest.fixture(scope='module')
def world(app):
    with app.app_context():
        live_branch = db_module.insert_id("INSERT INTO branches(code, name) VALUES('LIVEB','Live Dept')")
        old_branch = db_module.insert_id("INSERT INTO branches(code, name) VALUES('OLDB','Old Dept')")
        ay = db_module.insert_id("INSERT INTO academic_years(name,is_active) VALUES('2097-2098',1)")
        sem = db_module.insert_id("INSERT INTO semesters(number,label) VALUES(91,'S91')")
        for branch in (live_branch, old_branch):
            tt = db_module.insert_id(
                """INSERT INTO timetables(branch_id,academic_year_id,semester_id,code,name)
                   VALUES(?,?,?,?,?)""", (branch, ay, sem, f'T{branch}', f'T{branch}'))
            db_module.insert_id(
                """INSERT INTO feedback_forms(title,academic_year_id,semester_id,branch_id,
                       timetable_id,status,category,phase,snapshot_subject_code)
                   VALUES('Phase 1',?,?,?,?,'closed','main','phase1','S')""",
                (ay, sem, branch, tt))
        db_module.execute(
            """INSERT INTO semester_lifecycle(academic_year_id,semester_id,branch_id,status)
               VALUES(?,?,?,'archived')""", (ay, sem, old_branch))
        db_module.execute(
            """INSERT INTO dean_hod_phase_releases(branch_id, phase, published_at)
               VALUES(?,?,CURRENT_TIMESTAMP)""", (live_branch, 'phase1'))
        db_module.execute(
            """INSERT INTO dean_hod_phase_releases(branch_id, phase, published_at)
               VALUES(?,?,CURRENT_TIMESTAMP)""", (old_branch, 'phase1'))
        dean = _user('dean', 'HIDE_DEAN')
        hod = _user('hod', 'HIDE_HOD')
        for uid in (dean, hod):
            for b in (live_branch, old_branch):
                db_module.execute(
                    'INSERT INTO user_department_scopes(user_id, branch_id) VALUES(?,?)', (uid, b))
    return {'live': live_branch, 'old': old_branch}


def test_dean_phase_options_skip_archived_terms(app, world):
    from feedback_system import dean
    with app.app_context():
        opts = dean._phase_options([world['live'], world['old']])
    assert opts[world['live']] == ['phase1']
    assert opts[world['old']] == []


@pytest.mark.parametrize('role,path,login_path,url', [
    ('dean', 'HIDE_DEAN', '/dean/login', '/dean/historical'),
    ('hod', 'HIDE_HOD', '/hod/login', '/hod/history'),
])
def test_history_pages_only_ask_for_active_terms(app, world, monkeypatch, role, path, login_path, url):
    from helpers import login
    from feedback_system import analytics
    seen = {}
    real = analytics.term_history

    def spy(branch_ids, **kw):
        seen.update(kw)
        return real(branch_ids, **kw)
    monkeypatch.setattr(analytics, 'term_history', spy)
    c = app.test_client()
    assert login(c, login_path, {'emp_code': path, 'password': 'pass12345'}).status_code == 302
    # Even a hand-made query string cannot bring archived terms back.
    page = c.get(url + '?term_status=archived')
    assert page.status_code == 200
    assert seen.get('term_status') == 'active'
    assert 'Semester status' not in page.get_data(as_text=True)
