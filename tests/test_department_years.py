"""Two school Deans, a common department and distinct semester ownership."""
import pytest
import test_photo_import_no_limit as account_fixture
from test_semester_lifecycle import lifecycle_database_url
from feedback_system import db, semester_lifecycle as lifecycle
from helpers import login_as_test_user, token_from
from test_dean_add_one_hod import _form
from test_dean_school_import import _dean_client, _setup
from test_hod_semester_import import _book, _send


@pytest.fixture(autouse=True)
def database(monkeypatch):
    with lifecycle_database_url() as url:
        if url:
            create = account_fixture.create_app
            monkeypatch.setattr(account_fixture, 'create_app',
                                lambda config: create(dict(config, DATABASE_URL=url)))
        yield


def _client(app, emp):
    c = app.test_client()
    with app.app_context():
        db.execute('UPDATE users SET must_change_password=0, onboarding_complete=1, '
                   'email_verified=1 WHERE emp_code=?', (emp,))
    login_as_test_user(c, 'hod', emp)
    return c


def _second(client, years):
    return _form(client, employee_id='SH020', official_email='next@college.edu',
                 full_name='Next HOD', allowed_years=years)


def test_split_and_progress(monkeypatch):
    app = _setup(monkeypatch)
    a, b = [_dean_client(app, code) for code in ('SD001', 'SD002')]
    _form(a, allowed_years=['1'])
    _second(b, ['2','3','4'])
    with app.app_context():
        assert len(db.query('SELECT * FROM department_years')) == 4
        assert len(db.query("SELECT id FROM branches WHERE name='Computer Science'")) == 2
        app.config['ENFORCE_ARCHIVE_BEFORE_PROMOTION'] = True
    first, later = [_client(app, code) for code in ('SH010','SH020')]
    assert 'Semester 3 ·' not in first.get('/hod/import').text
    assert 'Semester 1 ·' not in later.get('/hod/import').text
    assert 'template (CSE)' in later.get('/hod/import').text
    data = _book({'CSE': [('FirstClass', 'T001', 'STU001')]})
    assert _send(first, data, semester='3').status_code == 403
    assert _send(later, data, semester='2').status_code == 403
    assert _send(first, data, semester='2').status_code == 200
    next_data = _book({'CSE': [('LaterClass', 'T002', 'STU001')]})
    assert _send(later, next_data, semester='3').status_code == 422
    with app.app_context():
        conn = db.get_db()
        source = lifecycle.list_terms(conn)[0]['token']
        lifecycle.archive_terms(conn, [source], None, 'completed', True)
        row = db.query('SELECT hod_id,branch_id FROM department_years WHERE study_year=1', one=True)
    a.post(f"/dean/hods/{row['hod_id']}/years/{row['branch_id']}", data={
        '_csrf': token_from(a, '/dean/hods'), 'allowed_years': ['2']})
    response = _send(later, next_data, semester='3')
    assert response.status_code == 200, response.text[:500]
    assert 'LaterClass' not in first.get('/hod/import').text
    assert 'FirstClass' not in later.get('/hod/import').text
    with app.app_context():
        assert len(db.query("SELECT id FROM users WHERE roll='STU001'")) == 1
        assert len(db.query('SELECT DISTINCT branch_id FROM timetables')) == 2
        assert len(db.query('SELECT * FROM enrollments')) == 2
        assert not db.query("""SELECT 1 FROM department_years y JOIN timetables t
            ON y.branch_id=t.branch_id JOIN semesters s ON t.semester_id=s.id
            WHERE (s.number=2 AND study_year<>1) OR (s.number=3 AND study_year=1)""")
    with app.app_context():
        from feedback_system.security import _load_scoped_branches
        for row in db.query('SELECT DISTINCT dean_id,hod_id,branch_id FROM department_years'):
            for role in ('dean', 'hod'):
                branches = _load_scoped_branches(row[role+'_id'], role)
                assert [(x['id'], x['code']) for x in branches] == [(row['branch_id'], 'CSE')]
    assert 'Next HOD' not in a.get('/dean/hods').text
    assert 'Single Hod' not in b.get('/dean/hods').text


def test_legacy_opt_in_and_overlap(monkeypatch):
    app = _setup(monkeypatch)
    a, b = [_dean_client(app, code) for code in ('SD001', 'SD002')]
    _form(a)
    _second(b, ['2'])
    with app.app_context():
        assert not db.query("SELECT id FROM users WHERE emp_code='SH020'")
        hod = db.query("SELECT id FROM users WHERE emp_code='SH010'", one=True)['id']
        branch = db.query("SELECT id FROM branches WHERE code='CSE'", one=True)['id']
    route = f'/dean/hods/{hod}/years/{branch}'
    assert b.post(route, data={'_csrf':token_from(b,'/dean/hods'), 'allowed_years':'1'}).status_code == 403
    a.post(route, data={'_csrf':token_from(a,'/dean/hods'), 'allowed_years':'1'})
    _second(b, ['1','2'])
    with app.app_context():
        assert len(db.query('SELECT * FROM department_years')) == 1
        assert not db.query("SELECT id FROM users WHERE emp_code='SH020'")
    _second(b, ['2'])
    first = _client(app, 'SH010')
    assert _send(first, _book({'CSE':[('T1', 'T001', 'STU001')]}), semester='1').status_code == 200
    a.post(route, data={'_csrf': token_from(a, '/dean/hods'), 'allowed_years':'3'})
    with app.app_context():
        assert db.query('SELECT 1 FROM department_years WHERE study_year=1')
    a.post(route, data={'_csrf':token_from(a,'/dean/hods'), 'allowed_years':['1','2']})
    with app.app_context():
        assert len(db.query('SELECT DISTINCT hod_id FROM department_years')) == 2


def test_csv_and_unrelated_department_transfer(monkeypatch):
    from test_dean_school_import import DEAN_URL, _post_csv
    app = _setup(monkeypatch)
    a, b = [_dean_client(app, code) for code in ('SD001', 'SD002')]
    _form(a, allowed_years=['1'], department_codes=['CSE', 'ECE'],
          department_names=['Computer Science', 'Electronics'])
    csv = ('employee_id,full_name,official_email,designation,department_codes,active,allowed_years\n'
           'SH020,Next HOD,next@college.edu,HOD,CSE,1,2|3|4\n')
    assert _post_csv(b, DEAN_URL, csv, '/dean/hods').status_code == 302
    first, later = [_client(app, code) for code in ('SH010', 'SH020')]
    assert _send(first, _book({'ECE': [('T1', 'T001', 'STU002')]}),
                 semester='2').status_code == 200
    with app.app_context():
        conn = db.get_db()
        source = lifecycle.list_terms(conn)[0]['token']
        lifecycle.archive_terms(conn, [source], None, 'completed', True)
        row = db.query("SELECT id FROM branches WHERE code='CSE'", one=True)
    assert later.get(f"/hod/import/template/{row['id']}.xlsx").status_code == 403
    data = _book({'CSE': [('T1', 'T002', 'STU002')]})
    response = _send(later, data, semester='3')
    assert response.status_code == 403 and 'another department' in response.text
    with app.app_context():
        assert len(db.query('SELECT * FROM enrollments')) == 1
