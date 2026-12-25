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


def test_archived_first_year_stays_with_original_dean(monkeypatch):
    from io import BytesIO
    from test_semester_lifecycle import make_form, answer
    from feedback_system import services
    app = _setup(monkeypatch)
    soc, freshmen = [_dean_client(app, code) for code in ('SD001', 'SD002')]
    _form(soc)
    old = _client(app, 'SH010')
    book = _book({'CSE': [('Original', 'T001', 'STU001')]})
    assert _send(old, book, semester='1').status_code == 200
    with app.app_context():
        bid = db.query("SELECT id FROM branches WHERE code='CSE'", one=True)['id']
        hid = db.query("SELECT id FROM users WHERE emp_code='SH010'", one=True)['id']
        sid = db.query('SELECT id FROM class_sessions', one=True)['id']
    route = f'/dean/hods/{hid}/years/{bid}'

    def release():
        return soc.post(route, data={'_csrf': token_from(soc, '/dean/hods'),
                                     'allowed_years': ['2', '3', '4']}, follow_redirects=True)

    fid = make_form(app, sid)
    answer(app, sid, fid, 'STU001')
    assert 'Semester 1 (2026-27) is still active' in release().text
    with app.app_context():
        conn = db.get_db()
        admin = conn.execute("SELECT id FROM users WHERE role='admin'").fetchone()[0]
        services.set_form_status(fid, 'closed', admin)
        token = lifecycle.list_terms(conn)[0]['token']
        lifecycle.archive_terms(conn, [token], None, 'complete', True)
    assert 'Study years saved' in release().text
    _second(freshmen, ['1'])
    new = _client(app, 'SH020')
    assert 'Original' in old.get('/hod/import').text
    assert 'Original' not in new.get('/hod/import').text
    other = _book({'CSE': [('NewBatch', 'T002', 'STU002')]})
    assert _send(old, other, semester='1').status_code == 403
    assert _send(new, other, semester='1').status_code == 422
    result = new.post('/hod/import', data={'_csrf': token_from(new, '/hod/import'),
        'semester': '1', 'academic_year': '2027-28', 'action': 'import',
        'workbook': (BytesIO(other), 'next.xlsx')})
    assert result.status_code == 200
    assert 'NewBatch' not in old.get('/hod/import').text
    with app.app_context():
        conn = db.get_db()
        with pytest.raises(lifecycle.LifecycleError, match='original department'):
            lifecycle.restore_term(conn, token, None, 'historical test')
        assert lifecycle.form_is_archived(conn, fid)
        assert services.get_form(fid)['branch_id'] == bid
        assert next(t for t in lifecycle.list_terms(conn) if t['token'] == token)['submissions'] == 1
        assert conn.execute("SELECT branch_id FROM timetables WHERE code='NewBatch'").fetchone()[0] != bid


def test_admin_shows_public_codes_and_edits_correct_hod(monkeypatch):
    from test_edit_hod_details import _edit
    app = _setup(monkeypatch)
    first = _dean_client(app, 'SD001')
    later = _dean_client(app, 'SD002')
    _form(first, allowed_years=['1'])
    _second(later, ['2', '3', '4'])
    admin = account_fixture._admin(app)
    page = '/admin/accounts/hod-dean'
    with app.app_context():
        row = db.query('SELECT branch_id, hod_id FROM department_years WHERE study_year=2', one=True)
        bid, hid = row['branch_id'], row['hod_id']
        storage = db.query('SELECT code FROM branches WHERE id=?', (bid,), one=True)['code']
    assert storage.startswith('CSE~')
    html = admin.get(page).text
    assert storage not in html
    assert html.count('<span class="chip">CSE</span>') >= 4
    assert f'data-depts="#{bid}"' in html
    assert f'value="#{bid}"> CSE · Years 2, 3, 4' in html
    assert storage not in admin.get('/admin/').text
    _edit(admin, page, f'{page}/{hid}/edit', employee_id='SH020',
          official_email='next@college.edu', department_codes=[f'#{bid}'])
    with app.app_context():
        assert db.query('SELECT name FROM users WHERE id=?', (hid,), one=True)['name'] == 'Renamed Hod'
        assert [r['branch_id'] for r in db.query(
            'SELECT branch_id FROM user_department_scopes WHERE user_id=?', (hid,))] == [bid]


def test_each_department_row_can_have_its_own_years(monkeypatch):
    app = _setup(monkeypatch)
    a = _dean_client(app, 'SD001')
    _form(a, department_codes=['CSE', 'ECE'], department_names=['Computer Science', 'Electronics'],
          department_years=['1', '2'])
    with app.app_context():
        rows = db.query("""SELECT r.code, y.study_year FROM department_years y
                           JOIN branches r ON r.id=y.root_id ORDER BY r.code""")
        assert [(r['code'], r['study_year']) for r in rows] == [('CSE', 1), ('ECE', 2)]


def test_per_department_years_text_is_checked():
    import pytest
    from feedback_system import department_years as dy
    assert dy.parse_by_code('1|2', ['A', 'B']) == {'A': [1, 2], 'B': [1, 2]}
    assert dy.parse_by_code('A:1;B:2|3', ['A', 'B']) == {'A': [1], 'B': [2, 3]}
    with pytest.raises(ValueError):
        dy.parse_by_code('C:1', ['A', 'B'])


def test_years_beyond_four_are_allowed_when_the_dean_ticks_them(monkeypatch):
    from feedback_system import department_years as dy
    assert dy.parse('5|6') == [5, 6] and dy.MAX_STUDY_YEARS >= 6
    app = _setup(monkeypatch)
    a = _dean_client(app, 'SD001')
    _form(a, department_codes=['BBA'], department_names=['Business Administration'],
          department_years=['1|2|3|4|5'])
    with app.app_context():
        branch = db.query("SELECT branch_id FROM department_years LIMIT 1")[0]['branch_id']
        assert dy.last_semester(branch) == 10
        assert dy.last_semester(10**6) == 8
