"""HOD portal shows a top notification once the Dean publishes Phase 1 / Phase 2 results."""
import os
import tempfile

import pytest

from feedback_system import create_app, hod_release
from feedback_system import db as db_module
from feedback_system.security import hash_password


@pytest.fixture(scope='module')
def app():
    tmpdir = tempfile.mkdtemp(prefix='ffs-notice-')
    return create_app({
        'TESTING': True, 'DATABASE': os.path.join(tmpdir, 'test.db'),
        'DATABASE_URL': None, 'SECRET_KEY': 'test-secret-notice',
        'AUTO_IMPORT': False, 'ADMIN_EMAIL': 'admin@college.edu',
        'ADMIN_PASSWORD': 'admin123', 'REQUIRE_ACCOUNT_SETUP': False,
    })


@pytest.fixture()
def hod_client(app, monkeypatch):
    with app.app_context():
        db_module.execute("INSERT OR IGNORE INTO branches(code, name) VALUES('CSE','Computer Science')")
        bid = db_module.query("SELECT id FROM branches WHERE code='CSE'", one=True)['id']
        db_module.execute('DELETE FROM dean_hod_phase_releases')
        if not db_module.query("SELECT id FROM users WHERE username='ntc_hod'", one=True):
            db_module.execute(
                """INSERT INTO users(role, username, emp_code, name, email, password_hash,
                                     is_active, onboarding_complete)
                   VALUES('hod','ntc_hod','ntc_hod','H','h@t.edu',?,1,1)""",
                (hash_password('pass12345'),))
        uid = db_module.query("SELECT id FROM users WHERE username='ntc_hod'", one=True)['id']
    monkeypatch.setattr(hod_release, 'scoped_branches',
                        lambda user: [{'id': bid, 'code': 'CSE', 'name': 'Computer Science'}])
    client = app.test_client()
    with client.session_transaction() as sess:
        sess['uid'] = uid
    return client, bid


def _release(bid, phase, when='2026-12-11T09:30:00+00:00'):
    db_module.execute(
        'INSERT INTO dean_hod_phase_releases(branch_id, phase, published_by, published_at) '
        'VALUES(?,?,?,?)', (bid, phase, None, when))


def test_no_notice_before_the_dean_publishes(app, hod_client):
    client, _ = hod_client
    assert 'release-notice' not in client.get('/hod/').get_data(as_text=True)


def test_notice_names_each_published_phase(app, hod_client):
    client, bid = hod_client
    with app.app_context():
        _release(bid, 'phase1')
        _release(bid, 'phase2', '2026-12-12T09:30:00+00:00')
    html = client.get('/hod/').get_data(as_text=True)
    assert 'The Dean has published results to you.' in html
    assert 'Phase 1 · 2026-12-11' in html and 'Phase 2 · 2026-12-12' in html
    assert 'href="/hod/?section=bands#tab-bands"' in html
    assert 'release-notice-go' in html


def test_notice_disappears_when_the_dean_unpublishes(app, hod_client):
    client, bid = hod_client
    with app.app_context():
        _release(bid, 'phase1')
    assert 'release-notice' in client.get('/hod/').get_data(as_text=True)
    with app.app_context():
        db_module.execute('DELETE FROM dean_hod_phase_releases WHERE branch_id=?', (bid,))
    assert 'release-notice' not in client.get('/hod/').get_data(as_text=True)


def test_notice_key_changes_on_republish(app, hod_client):
    _, bid = hod_client
    with app.app_context():
        _release(bid, 'phase1', '2026-12-11T09:30:00+00:00')
        first = hod_release.release_notices({'role': 'hod', 'id': 1})[0]['key']
        db_module.execute('DELETE FROM dean_hod_phase_releases')
        _release(bid, 'phase1', '2026-12-15T10:00:00+00:00')
        second = hod_release.release_notices({'role': 'hod', 'id': 1})[0]['key']
    assert first != second


def test_other_roles_get_no_notices(app):
    with app.app_context():
        assert hod_release.release_notices({'role': 'dean', 'id': 1}) == []
        assert hod_release.release_notices(None) == []
