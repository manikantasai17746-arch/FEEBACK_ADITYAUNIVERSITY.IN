"""A department whose HOD the Dean removed must leave the Dean dashboard."""
import os
import tempfile

import pytest

from feedback_system import create_app
from feedback_system import db as db_module
from feedback_system import dean
from feedback_system.security import hash_password


@pytest.fixture(scope='module')
def app():
    tmpdir = tempfile.mkdtemp(prefix='ffs-deanremoved-')
    yield create_app({
        'TESTING': True, 'DATABASE': os.path.join(tmpdir, 'test.db'),
        'DATABASE_URL': None, 'SECRET_KEY': 'test-secret-dean-removed',
        'AUTO_IMPORT': False, 'ADMIN_EMAIL': 'admin@college.edu',
        'ADMIN_PASSWORD': 'admin123', 'REQUIRE_ACCOUNT_SETUP': False,
    })


def _user(role, code):
    return db_module.insert_id(
        """INSERT INTO users(role, username, emp_code, name, email, password_hash,
                             is_active, onboarding_complete)
           VALUES(?,?,?,?,?,?,1,1)""",
        (role, code, code, code, f'{code.lower()}@t.edu', hash_password('pass12345')))


def _setup():
    """Dean scoped to RA/RB/RC; one HOD per department (department scopes only)."""
    dean_id = _user('dean', 'RDEAN')
    branches, hods = {}, {}
    for code in ('RA', 'RB', 'RC'):
        bid = db_module.insert_id("INSERT INTO branches(code, name) VALUES(?,?)",
                                  (code, f'Dept {code}'))
        branches[code] = dict(id=bid, code=code, name=f'Dept {code}')
        db_module.execute('INSERT INTO user_department_scopes(user_id, branch_id) VALUES(?,?)',
                          (dean_id, bid))
        hid = _user('hod', f'H{code}')
        hods[code] = hid
        db_module.execute('INSERT INTO user_department_scopes(user_id, branch_id) VALUES(?,?)',
                          (hid, bid))
        db_module.execute(
            'INSERT INTO dean_hod_assignments(dean_user_id, hod_user_id, created_by) '
            'VALUES(?,?,?)', (dean_id, hid, dean_id))
    return dean_id, branches, hods


def _remove(dean_id, hod_id):
    db_module.execute('DELETE FROM dean_hod_assignments WHERE dean_user_id=? AND hod_user_id=?',
                      (dean_id, hod_id))
    db_module.execute('INSERT INTO dean_hod_exclusions(dean_user_id, hod_user_id) VALUES(?,?)',
                      (dean_id, hod_id))
    db_module.execute("UPDATE users SET is_active=0 WHERE id=?", (hod_id,))


def test_removed_hod_departments_leave_dashboard_rows_and_chart(app):
    with app.test_request_context():
        dean_id, branches, hods = _setup()
        user = {'id': dean_id, 'role': 'dean'}
        everything = list(branches.values())

        before = dean._dashboard_data(user, everything, None, None, None)
        assert {r['code'] for r in before['rows']} == {'RA', 'RB', 'RC'}

        _remove(dean_id, hods['RA'])
        _remove(dean_id, hods['RB'])
        after = dean._dashboard_data(user, everything, None, None, None)

    assert [r['code'] for r in after['rows']] == ['RC']
    assert [c['code'] for c in after['chart']] == ['RC']
    assert after['rows'][0]['hod'] == 'HRC'
    assert after['branch_count'] == 1
    assert after['hod_count'] == 1


def test_dashboard_page_hides_removed_hod_departments(app):
    from helpers import login
    with app.app_context():
        dean_id = db_module.query("SELECT id FROM users WHERE username='RDEAN'", one=True)['id']
    c = app.test_client()
    r = login(c, '/dean/login', {'emp_code': 'RDEAN', 'password': 'pass12345'})
    assert r.status_code == 302
    html = c.get('/dean/').get_data(as_text=True)
    assert '<td title="Dept RC">RC</td>' in html
    assert '<td title="Dept RA">' not in html and '<td title="Dept RB">' not in html
    assert '<span>RA</span>' not in html and '<span>RB</span>' not in html   # chart labels


def test_dean_with_no_hods_left_sees_empty_state_not_a_crash(app):
    from helpers import login
    with app.app_context():
        dean_id = db_module.query("SELECT id FROM users WHERE username='RDEAN'", one=True)['id']
        _remove(dean_id, db_module.query("SELECT id FROM users WHERE username='HRC'",
                                         one=True)['id'])
    c = app.test_client()
    login(c, '/dean/login', {'emp_code': 'RDEAN', 'password': 'pass12345'})
    for url in ('/dean/', '/dean/publication'):
        r = c.get(url)
        assert r.status_code == 200
    assert 'No departments to show' in c.get('/dean/').get_data(as_text=True)


def test_picker_options_drop_removed_hod_departments(app):
    from feedback_system.security import scoped_branches
    with app.test_request_context():
        dean_id = db_module.query("SELECT id FROM users WHERE username='RDEAN'", one=True)['id']
        user = {'id': dean_id, 'role': 'dean'}
        assert [b['code'] for b in scoped_branches(user, all_departments=True)] == []

def test_publication_page_lists_no_removed_departments(app):
    from helpers import login
    c = app.test_client()
    login(c, '/dean/login', {'emp_code': 'RDEAN', 'password': 'pass12345'})
    html = c.get('/dean/publication').get_data(as_text=True)
    assert 'Dept RA' not in html and 'Dept RB' not in html and 'Dept RC' not in html


def test_publication_and_teacher_reports_lists_hide_removed_departments(app):
    """Publish-phase list, summary and Teacher Reports picker use the same scope."""
    from helpers import login
    with app.app_context():
        dean_id = db_module.query("SELECT id FROM users WHERE username='RDEAN'", one=True)['id']
        hid = db_module.query("SELECT id FROM users WHERE username='HRC'", one=True)['id']
        # bring RC's HOD back so exactly one department is in scope
        db_module.execute('DELETE FROM dean_hod_exclusions WHERE dean_user_id=? AND hod_user_id=?',
                          (dean_id, hid))
        db_module.execute('UPDATE users SET is_active=1 WHERE id=?', (hid,))
        db_module.execute('INSERT INTO dean_hod_assignments(dean_user_id, hod_user_id, '
                          'created_by) VALUES(?,?,?)', (dean_id, hid, dean_id))
    c = app.test_client()
    login(c, '/dean/login', {'emp_code': 'RDEAN', 'password': 'pass12345'})
    for url in (f'/dean/publication?hod_id={hid}', '/dean/teacher-reports', '/dean/'):
        html = c.get(url).get_data(as_text=True)
        if url != '/dean/teacher-reports':     # no picker with a single department
            assert 'Dept RC' in html, url
        assert 'Dept RA' not in html and 'Dept RB' not in html, url
