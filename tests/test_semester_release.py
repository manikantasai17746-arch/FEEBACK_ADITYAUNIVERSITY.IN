"""Dean can release one semester's phase results to the HOD instead of the whole phase."""
import os
import tempfile

import pytest

from feedback_system import create_app, dean, hod_release, scoring, teacher_report
from feedback_system import db as db_module
from feedback_system.category_forms import unrelease_for_new_phase
from feedback_system.security import hash_password
from helpers import token_from


@pytest.fixture(scope='module')
def app():
    tmpdir = tempfile.mkdtemp(prefix='ffs-semrel-')
    return create_app({
        'TESTING': True, 'DATABASE': os.path.join(tmpdir, 'test.db'),
        'DATABASE_URL': None, 'SECRET_KEY': 'test-secret-semrel',
        'AUTO_IMPORT': False, 'ADMIN_EMAIL': 'admin@college.edu',
        'ADMIN_PASSWORD': 'admin123', 'REQUIRE_ACCOUNT_SETUP': False,
    })


@pytest.fixture()
def world(app):
    with app.app_context():
        db_module.execute("INSERT OR IGNORE INTO branches(code, name) VALUES('ECE','Electronics')")
        branch = db_module.query("SELECT id FROM branches WHERE code='ECE'", one=True)['id']
        sems = {}
        for n in (1, 3):
            db_module.execute('INSERT OR IGNORE INTO semesters(number, label) VALUES(?,?)',
                              (n, f'Semester {n}'))
            sems[n] = db_module.query('SELECT id FROM semesters WHERE number=?', (n,),
                                      one=True)['id']
        for table in ('dean_hod_releases', 'dean_hod_phase_releases',
                      'dean_hod_semester_releases'):
            db_module.execute(f'DELETE FROM {table}')
        db_module.execute("DELETE FROM feedback_forms")
        forms = {}
        for n in (1, 3):
            forms[n] = db_module.insert_id(
                """INSERT INTO feedback_forms(title, semester_id, branch_id, status, phase,
                       category, published_at) VALUES(?,?,?,'closed','phase1','main',
                       '2026-12-01T10:00:00')""", (f'S{n}', sems[n], branch))
        db_module.get_db().commit()
        if not db_module.query("SELECT id FROM users WHERE username='semrel_dean'", one=True):
            db_module.execute(
                """INSERT INTO users(role, username, emp_code, name, email, password_hash,
                                     is_active, onboarding_complete)
                   VALUES('dean','semrel_dean','semrel_dean','D','d@t.edu',?,1,1)""",
                (hash_password('pass12345'),))
        dean_id = db_module.query("SELECT id FROM users WHERE username='semrel_dean'",
                                  one=True)['id']
        return {'branch': branch, 'sems': sems, 'forms': forms, 'dean': dean_id}


def _semester_rows(branch):
    return {(r['semester_number'], r['phase']) for r in db_module.query(
        'SELECT semester_number, phase FROM dean_hod_semester_releases WHERE branch_id=?',
        (branch,))}


@pytest.fixture()
def dean_client(app, world, monkeypatch):
    monkeypatch.setattr(dean, '_dean_branches',
                        lambda user: [{'id': world['branch'], 'code': 'ECE', 'name': 'E',
                                       'sem_label': 'ECE'}])
    monkeypatch.setattr(dean, '_notify_hods_of_phase_release', lambda *a: (0, [], 0))
    monkeypatch.setattr(dean, '_hod_choices', lambda *_: [
        {'id': 99, 'name': 'Test HOD', 'emp_code': 'H99', 'branches': [world['branch']]}])
    client = app.test_client()
    with client.session_transaction() as sess:
        sess['uid'] = world['dean']
    _post = client.post
    tok = token_from(client, '/dean/publication?hod_id=99')
    client.post = lambda path, **kw: _post(path, data={'_csrf': tok}, **kw)
    return client


def test_gate_allows_only_the_released_semester(app, world):
    with app.app_context():
        db_module.execute(
            """INSERT INTO dean_hod_semester_releases(branch_id, semester_number, phase,
                   published_at) VALUES(?,1,'phase1','2026-12-02T09:00:00')""",
            (world['branch'],))
        releases = hod_release.released_phase_map()
        assert releases[world['branch']] == {'phase1@1'}
        assert hod_release.is_phase_released(world['branch'], 'phase1', 1)
        assert not hod_release.is_phase_released(world['branch'], 'phase1', 3)
        assert hod_release.is_phase_released(world['branch'], 'phase1')   # some semester
        assert not hod_release.is_phase_released(world['branch'], 'phase2')
        sql, args = hod_release.phase_predicate('f', [world['branch']])
        ids = {r['id'] for r in db_module.query(
            f'SELECT f.id FROM feedback_forms f WHERE {sql}', tuple(args))}
        assert ids == {world['forms'][1]}


def test_scoring_and_reports_follow_the_semester(app, world):
    with app.app_context():
        db_module.execute(
            """INSERT INTO dean_hod_semester_releases(branch_id, semester_number, phase,
                   published_at) VALUES(?,3,'phase1','2026-12-02T09:00:00')""",
            (world['branch'],))
        releases = hod_release.released_phase_map()
        got = {r['form_id'] for r in scoring.faculty_scores_for_branches(
            [world['branch']], min_responses=0, phase_releases=releases)}
        assert world['forms'][1] not in got
        assert not any(t for t in teacher_report.teachers_with_reports(
            [world['branch']], releases))


def test_whole_phase_still_covers_every_semester(app, world):
    with app.app_context():
        db_module.execute(
            """INSERT INTO dean_hod_phase_releases(branch_id, phase, published_at)
               VALUES(?, 'phase1', '2026-12-02T09:00:00')""", (world['branch'],))
        sql, args = hod_release.phase_predicate('f', [world['branch']])
        ids = {r['id'] for r in db_module.query(
            f'SELECT f.id FROM feedback_forms f WHERE {sql}', tuple(args))}
        assert ids == set(world['forms'].values())


def test_dean_releases_and_unreleases_one_semester(app, world, dean_client):
    b = world['branch']
    r = dean_client.post(f'/dean/publication/{b}/phase1/semester/1/release')
    assert r.status_code == 302
    with app.app_context():
        assert _semester_rows(b) == {(1, 'phase1')}
    page = dean_client.get('/dean/publication?hod_id=99').get_data(as_text=True)
    assert 'Semester 1' in page and 'Semester 3' in page
    assert 'data-no-loader data-publish-semester' in page
    assert 'aria-live="polite">Yes, publish' in page
    assert f'unrel{b}phase1s1' in page and f'rel{b}phase1s3' in page
    dean_client.post(f'/dean/publication/{b}/phase1/semester/1/unrelease')
    with app.app_context():
        assert _semester_rows(b) == set()


def test_semester_without_forms_is_rejected(app, world, dean_client):
    r = dean_client.post(f"/dean/publication/{world['branch']}/phase2/semester/1/release")
    assert r.status_code == 404
    with app.app_context():
        assert _semester_rows(world['branch']) == set()


def test_whole_department_release_is_removed(app, world, dean_client):
    b = world['branch']
    dean_client.post(f'/dean/publication/{b}/phase1/semester/1/release')
    assert dean_client.post(f'/dean/publication/{b}/phase1/release').status_code == 404
    with app.app_context():
        assert _semester_rows(b) == {(1, 'phase1')}
        assert hod_release.released_phase_map()[b] == {'phase1@1'}


def test_new_form_in_a_released_semester_revokes_only_that_release(app, world):
    with app.app_context():
        conn = db_module.get_db()
        for n in (1, 3):
            conn.execute(
                """INSERT INTO dean_hod_semester_releases(branch_id, semester_number, phase,
                       published_at) VALUES(?,?, 'phase1', '2026-12-02T09:00:00')""",
                (world['branch'], n))
        new = conn.execute(
            """INSERT INTO feedback_forms(title, semester_id, branch_id, status, phase,
                   category, published_at) VALUES('N',?,?,'open','phase1','main',
                   '2026-12-05T10:00:00')""", (world['sems'][1], world['branch'])).lastrowid
        assert unrelease_for_new_phase(conn, new) is True
        assert _semester_rows(world['branch']) == {(3, 'phase1')}
        conn.rollback()


def test_hod_notice_names_the_semester(app, world, monkeypatch):
    with app.app_context():
        db_module.execute(
            """INSERT INTO dean_hod_semester_releases(branch_id, semester_number, phase,
                   published_at) VALUES(?,1,'phase1','2026-12-02T09:00:00')""",
            (world['branch'],))
        user = {'id': 1, 'role': 'hod'}
        monkeypatch.setattr(hod_release, 'scoped_branches',
                            lambda u: [{'id': world['branch'], 'code': 'ECE'}])
        notices = hod_release.release_notices(user)
        assert [n['label'] for n in notices] == ['Phase 1 · Semester 1']


def test_publish_is_blocked_while_forms_are_still_open(app, world, dean_client):
    b = world['branch']
    with app.app_context():
        db_module.execute("UPDATE feedback_forms SET status='open' WHERE id=?",
                          (world['forms'][1],))
    page = dean_client.get('/dean/publication?hod_id=99').get_data(as_text=True)
    assert f'data-release="rel{b}phase1s1"' not in page      # Sem 1 button disabled
    assert f'data-release="rel{b}phase1s3"' in page          # Sem 3 is fully closed
    assert f'data-release="rel{b}phase1"' not in page        # whole phase has an open form
    dean_client.post(f'/dean/publication/{b}/phase1/semester/1/release')
    dean_client.post(f'/dean/publication/{b}/phase1/release')
    with app.app_context():
        assert _semester_rows(b) == set()
        assert b not in hod_release.released_phase_map()
    dean_client.post(f'/dean/publication/{b}/phase1/semester/3/release')
    with app.app_context():
        assert _semester_rows(b) == {(3, 'phase1')}


def test_old_phase_release_can_be_revoked_but_not_recreated(app, world, dean_client):
    b = world['branch']
    with app.app_context():
        db_module.execute(
            """INSERT INTO dean_hod_phase_releases(branch_id, phase, published_at)
               VALUES(?, 'phase1', '2026-12-02T09:00:00')""", (b,))
    html = dean_client.get('/dean/publication?hod_id=99').get_data(as_text=True)
    assert 'Unpublish all semesters' in html
    assert f'/publication/{b}/phase1/release' not in html
    assert dean_client.post(f'/dean/publication/{b}/phase1/unrelease').status_code == 302
    with app.app_context():
        assert b not in hod_release.released_phase_map()


def test_both_semester_phases_preserve_explicit_filter(app, world):
    with app.app_context():
        branch = world['branch']
        db_module.execute("UPDATE feedback_forms SET phase='phase2' WHERE id=?",
                          (world['forms'][3],))

        def visible(releases, phase=None):
            return {r['form_id'] for r in scoring.faculty_scores_for_branches(
                [branch], min_responses=0, phase_releases={branch: releases}, phase=phase)}

        both = {'phase1@1', 'phase2@3'}
        assert visible(both) == set(world['forms'].values())
        assert visible(both, 'phase1') == {world['forms'][1]}
        assert visible({'phase2@3'}) == {world['forms'][3]}
        assert visible({'phase2@3'}, 'phase1') == set()
