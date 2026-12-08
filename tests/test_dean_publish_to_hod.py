"""Dean 'Publish to HOD': HOD result pages stay closed until the Dean releases the department."""
import os
import tempfile

import pytest

from feedback_system import create_app
from feedback_system import db as db_module
from feedback_system.security import hash_password


@pytest.fixture(scope='module')
def app():
    tmpdir = tempfile.mkdtemp(prefix='ffs-release-')
    return create_app({
        'TESTING': True, 'DATABASE': os.path.join(tmpdir, 'test.db'), 'DATABASE_URL': None,
        'SECRET_KEY': 'test-secret-release', 'AUTO_IMPORT': False, 'ADMIN_EMAIL': 'a@college.edu',
        'ADMIN_PASSWORD': 'admin123', 'REQUIRE_ACCOUNT_SETUP': False,
    })


def _user(role, code):
    db_module.execute(
        """INSERT INTO users(role, username, emp_code, name, email, password_hash, is_active,
                             onboarding_complete) VALUES(?,?,?,?,?,?,1,1)""",
        (role, code, code, code, f'{code.lower()}@t.edu', hash_password('pass12345')))
    return db_module.query('SELECT id FROM users WHERE username=?', (code,), one=True)['id']


@pytest.fixture(scope='module')
def world(app):
    with app.app_context():
        ids = {}
        for code in ('CSE', 'MECH'):
            db_module.execute('INSERT INTO branches(code, name) VALUES(?,?)', (code, code + ' Dept'))
            ids[code] = db_module.query('SELECT id FROM branches WHERE code=?', (code,), one=True)['id']
        for role, code, branch in (('dean', 'DEANC', 'CSE'), ('hod', 'HODC', 'CSE'),
                                   ('dean', 'DEANM', 'MECH')):
            uid = _user(role, code)
            ids[code] = uid
            db_module.execute('INSERT INTO user_department_scopes(user_id, branch_id, is_primary) '
                              'VALUES(?,?,1)', (uid, ids[branch]))
        return ids


def _client(app, uid, role):
    client = app.test_client()
    with client.session_transaction() as session:
        session.update(uid=uid, role=role, token='release-csrf')
    return client


def _released(app):
    with app.app_context():
        return {r['branch_id'] for r in db_module.query('SELECT branch_id FROM dean_hod_releases')}


def test_hod_results_are_closed_until_the_dean_publishes(app, world):
    hod = _client(app, world['HODC'], 'hod')
    assert hod.get('/hod/results').status_code == 403
    assert hod.get('/hod/').status_code == 200            # the dashboard itself still opens
    assert b'not published yet' in hod.get('/hod/').data

    dean = _client(app, world['DEANC'], 'dean')
    done = dean.post(f"/dean/publication/{world['CSE']}/release", data={'_csrf': 'release-csrf'})
    assert done.status_code == 302
    assert _released(app) == {world['CSE']}

    assert hod.get('/hod/results').status_code == 200
    assert b'not published yet' not in hod.get('/hod/').data


def test_publishing_twice_keeps_one_record_and_keeps_the_first_time(app, world):
    dean = _client(app, world['DEANC'], 'dean')
    with app.app_context():
        first = db_module.query('SELECT published_at FROM dean_hod_releases WHERE branch_id=?',
                                (world['CSE'],), one=True)['published_at']
    assert dean.post(f"/dean/publication/{world['CSE']}/release",
                     data={'_csrf': 'release-csrf'}).status_code == 302
    with app.app_context():
        rows = db_module.query('SELECT published_at FROM dean_hod_releases WHERE branch_id=?',
                               (world['CSE'],))
    assert [r['published_at'] for r in rows] == [first]


def test_dean_cannot_publish_another_department_and_hod_cannot_publish(app, world):
    other = _client(app, world['DEANM'], 'dean')
    assert other.post(f"/dean/publication/{world['CSE']}/release",
                      data={'_csrf': 'release-csrf'}).status_code == 403
    hod = _client(app, world['HODC'], 'hod')
    assert hod.post(f"/dean/publication/{world['MECH']}/release",
                    data={'_csrf': 'release-csrf'}).status_code == 403
    assert world['MECH'] not in _released(app)


def test_publish_needs_a_csrf_token(app, world):
    dean = _client(app, world['DEANM'], 'dean')
    assert dean.post(f"/dean/publication/{world['MECH']}/release").status_code == 400
    assert world['MECH'] not in _released(app)
