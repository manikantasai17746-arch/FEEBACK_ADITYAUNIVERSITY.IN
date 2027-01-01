"""Dean adds a single HOD from the form (same checks as the CSV import)."""
from feedback_system import db, dean as dean_module, mailer
from helpers import get_csrf
from test_dean_school_import import _dean_client, _setup

ADD_URL = '/dean/hods/add-one'


def _form(client, **overrides):
    tok = get_csrf(client.get('/dean/hods').get_data(as_text=True))
    data = {'_csrf': tok, 'employee_id': 'SH010', 'full_name': 'Single Hod',
            'official_email': 'single@college.edu', 'designation': 'Head of Department',
            'department_codes': 'CSE', 'department_names': 'Computer Science', 'active': '1'}
    data.update(overrides)
    return client.post(ADD_URL, data=data)


def test_dean_adds_one_hod_and_links_to_dean(monkeypatch):
    app = _setup(monkeypatch)
    dean = _dean_client(app, 'SD001')
    r = _form(dean)
    assert r.status_code == 302
    with app.app_context():
        hod = db.query("SELECT id, role, is_active FROM users WHERE emp_code='SH010'", one=True)
        assert hod and hod['role'] == 'hod' and hod['is_active'] == 1
        d = db.query("SELECT id FROM users WHERE emp_code='SD001'", one=True)
        link = db.query('SELECT 1 FROM dean_hod_assignments WHERE dean_user_id=? AND hod_user_id=?',
                        (d['id'], hod['id']), one=True)
        assert link is not None


def test_one_login_for_multiple_department_rows(monkeypatch):
    app = _setup(monkeypatch)
    dean = _dean_client(app, 'SD001')
    assert b'Add department' in dean.get('/dean/hods').data
    response = _form(dean, department_codes=['CSE', 'AIML', 'BCA', ' cse '],
                     department_names=['Computer Science', '', 'Computer Applications', ''])
    assert response.status_code == 302
    with app.app_context():
        rows = db.query(
            """SELECT u.id, b.code, b.name, s.is_primary
               FROM users u JOIN user_department_scopes s ON s.user_id=u.id
               JOIN branches b ON b.id=s.branch_id
               WHERE u.emp_code='SH010' ORDER BY b.code""")
        assert len({row['id'] for row in rows}) == 1
        assert [(r['code'], r['name'], r['is_primary']) for r in rows] == [
            ('AIML', 'AIML', 0), ('BCA', 'Computer Applications', 0), ('CSE', 'Computer Science', 1)]
        assert len(db.query('SELECT 1 FROM dean_hod_assignments WHERE hod_user_id=?',
                            (rows[0]['id'],))) == 1
    assert 'AIML, BCA, CSE' in dean.get('/dean/hods').get_data(as_text=True)


def test_single_add_rejects_duplicate_employee_id(monkeypatch):
    app = _setup(monkeypatch)
    dean = _dean_client(app, 'SD001')
    _form(dean)
    r = _form(dean, official_email='other@college.edu')
    assert r.status_code == 302
    with app.app_context():
        count = db.query("SELECT COUNT(*) AS n FROM users WHERE emp_code='SH010'", one=True)['n']
        assert count == 1


def test_single_add_rejects_department_of_another_school(monkeypatch):
    app = _setup(monkeypatch)
    dean = _dean_client(app, 'SD001')
    with app.app_context():
        db.execute("INSERT INTO branches(code, name, school_code) VALUES('ECE','Electronics','SOE')")
    _form(dean, employee_id='SH011', official_email='ece@college.edu',
          department_codes=['CSE', 'ECE'], department_names=['Computer Science', 'Electronics'])
    with app.app_context():
        assert not db.query("SELECT 1 FROM users WHERE emp_code='SH011'")
        assert not db.query("SELECT 1 FROM branches WHERE code='CSE'")


def test_remove_requires_typed_hod_name(monkeypatch):
    app = _setup(monkeypatch)
    dean = _dean_client(app, 'SD001')
    _form(dean)
    with app.app_context():
        hod_id = db.query("SELECT id FROM users WHERE emp_code='SH010'", one=True)['id']
    tok = get_csrf(dean.get('/dean/hods').get_data(as_text=True))
    dean.post(f'/dean/hods/{hod_id}/remove', data={'_csrf': tok, 'confirm_name': 'wrong name'})
    with app.app_context():
        assert db.query('SELECT 1 FROM dean_hod_assignments WHERE hod_user_id=?', (hod_id,), one=True)
    dean.post(f'/dean/hods/{hod_id}/remove', data={'_csrf': tok, 'confirm_name': 'single hod'})
    with app.app_context():
        assert not db.query('SELECT 1 FROM dean_hod_assignments WHERE hod_user_id=?', (hod_id,), one=True)


def test_remove_form_carries_name_for_prompt(monkeypatch):
    monkeypatch.setenv('CSP_ENFORCE', '1')
    app = _setup(monkeypatch)
    dean = _dean_client(app, 'SD001')
    _form(dean)
    response = dean.get('/dean/hods')
    html = response.get_data(as_text=True)
    assert 'Content-Security-Policy' in response.headers
    assert "script-src 'self' 'nonce-" in response.headers['Content-Security-Policy']
    assert 'data-name="Single Hod"' in html
    assert 'data-hod-removal' in html
    assert '/static/js/dean_hods.js' in html
    assert 'onsubmit=' not in html
    assert 'confirm_name' in html


def test_removed_shared_hod_does_not_reappear_on_dean_dashboard(monkeypatch):
    app = _setup(monkeypatch)
    client = _dean_client(app, 'SD001')
    _form(client)
    with app.app_context():
        hod_id = db.query("SELECT id FROM users WHERE emp_code='SH010'", one=True)['id']
        dean_id = db.query("SELECT id FROM users WHERE emp_code='SD001'", one=True)['id']
        other_dean_id = db.query("SELECT id FROM users WHERE emp_code='SD002'", one=True)['id']
        duplicate_id = db.insert_id(
            """INSERT INTO users(role, username, email, name, emp_code, password_hash,
                                 is_active)
               SELECT role, username || '.duplicate', email, name, emp_code, password_hash,
                      is_active
               FROM users WHERE id=?""", (hod_id,))
        db.execute(
            'INSERT INTO dean_hod_assignments(dean_user_id, hod_user_id) VALUES(?,?)',
            (dean_id, duplicate_id))
        db.execute(
            'INSERT INTO dean_hod_assignments(dean_user_id, hod_user_id) VALUES(?,?)',
            (other_dean_id, hod_id))

    token = get_csrf(client.get('/dean/hods').get_data(as_text=True))
    result = client.post(f'/dean/hods/{hod_id}/remove',
                         data={'_csrf': token, 'confirm_name': 'Single Hod'})
    assert result.status_code == 302

    with app.app_context():
        dean = db.query("SELECT id, role FROM users WHERE emp_code='SD001'", one=True)
        assert db.query('SELECT is_active FROM users WHERE id=?', (hod_id,), one=True)['is_active']
        # Simulate a historical exclusion for one account plus a duplicate
        # account that still has an assignment.
        assert db.query(
            'SELECT 1 FROM dean_hod_exclusions WHERE dean_user_id=? AND hod_user_id=?',
            (dean['id'], duplicate_id), one=True)
        db.execute(
            'DELETE FROM dean_hod_exclusions WHERE dean_user_id=? AND hod_user_id=?',
            (dean['id'], duplicate_id))
        db.execute(
            'INSERT INTO dean_hod_assignments(dean_user_id, hod_user_id) VALUES(?,?)',
            (dean['id'], duplicate_id))
        branches = dean_module._dean_branches(dean, all_departments=True)
        data = dean_module._dashboard_data(
            dean, branches, None, None, None)
        # No active HOD is left, so no department rows are built at all
        # (departments of removed HODs no longer linger with a blank HOD).
        assert data is None
        assert db.query(
            'SELECT 1 FROM dean_hod_exclusions WHERE dean_user_id=? AND hod_user_id=?',
            (dean['id'], hod_id), one=True)

    assert 'Single Hod' not in client.get('/dean/hods').get_data(as_text=True)
    assert 'Single Hod' not in client.get('/dean/').get_data(as_text=True)

    with app.app_context():
        db.execute(
            'DELETE FROM dean_hod_assignments WHERE dean_user_id=? AND hod_user_id=?',
            (dean_id, duplicate_id))
    token = get_csrf(client.get('/dean/hods').get_data(as_text=True))
    client.post('/dean/hods', data={'_csrf': token, 'hod_id': str(hod_id)})
    assert client.get('/dean/hods').get_data(as_text=True).count('<td>Single Hod</td>') == 1


def _remove_hod(client, hod_id, name='single hod'):
    tok = get_csrf(client.get('/dean/hods').get_data(as_text=True))
    r = client.post(f'/dean/hods/{hod_id}/remove', data={'_csrf': tok, 'confirm_name': name})
    assert r.status_code == 302


def test_removed_hod_can_be_added_again_with_add_one(monkeypatch):
    app = _setup(monkeypatch)
    dean = _dean_client(app, 'SD001')
    _form(dean)
    with app.app_context():
        hod_id = db.query("SELECT id FROM users WHERE emp_code='SH010'", one=True)['id']
        dean_id = db.query("SELECT id FROM users WHERE emp_code='SD001'", one=True)['id']
    _remove_hod(dean, hod_id)
    with app.app_context():
        assert not db.query('SELECT id FROM users WHERE id=?', (hod_id,), one=True)

    _form(dean, department_codes='CSE|AIML|BCA',
          department_names='Computer Science|AI and ML|Computer Applications')
    with app.app_context():
        new_id = db.query("SELECT id FROM users WHERE emp_code='SH010'", one=True)['id']
        assert new_id != hod_id
        hod_id = new_id
        departments = db.query('SELECT b.code FROM branches b JOIN user_department_scopes s '
                               'ON b.id=s.branch_id WHERE s.user_id=?', (hod_id,))
        assert {r['code'] for r in departments} == {'CSE', 'AIML', 'BCA'}
        assert db.query("SELECT COUNT(*) AS n FROM users WHERE emp_code='SH010'",
                        one=True)['n'] == 1
        assert db.query('SELECT is_active FROM users WHERE id=?', (hod_id,), one=True)['is_active'] == 1
        assert db.query('SELECT 1 FROM dean_hod_assignments WHERE dean_user_id=? AND hod_user_id=?',
                        (dean_id, hod_id), one=True)
        assert not db.query('SELECT 1 FROM dean_hod_exclusions WHERE dean_user_id=? '
                            'AND hod_user_id=?', (dean_id, hod_id), one=True)
    assert '<td>Single Hod</td>' in dean.get('/dean/hods').get_data(as_text=True)


def test_removed_hod_can_be_added_again_with_csv_and_blank_line_is_ignored(monkeypatch):
    import io
    app = _setup(monkeypatch)
    dean = _dean_client(app, 'SD001')
    _form(dean)
    with app.app_context():
        hod_id = db.query("SELECT id FROM users WHERE emp_code='SH010'", one=True)['id']
    _remove_hod(dean, hod_id)
    csv_text = ('employee_id,full_name,official_email,designation,department_codes,'
                'department_names,active\n'
                'SH010,Single Hod,single@college.edu,Head of Department,CSE,Computer Science,1\n'
                ',,,,,,\n')
    tok = get_csrf(dean.get('/dean/hods').get_data(as_text=True))
    r = dean.post('/dean/hods/import', data={
        '_csrf': tok, 'csv_file': (io.BytesIO(csv_text.encode()), 'hods.csv')},
        content_type='multipart/form-data')
    assert r.status_code == 302
    with app.app_context():
        assert db.query("SELECT is_active FROM users WHERE emp_code='SH010'",
                        one=True)['is_active'] == 1
    assert '<td>Single Hod</td>' in dean.get('/dean/hods').get_data(as_text=True)


def test_hod_removed_by_another_dean_cannot_be_taken_over(monkeypatch):
    app = _setup(monkeypatch)
    first = _dean_client(app, 'SD001')
    _form(first)
    with app.app_context():
        hod_id = db.query("SELECT id FROM users WHERE emp_code='SH010'", one=True)['id']
    # Simulate the legacy disable-only removal, which must remain owner-scoped.
    with app.app_context():
        db.execute('INSERT INTO dean_hod_exclusions(dean_user_id, hod_user_id) '
                   'SELECT dean_user_id, hod_user_id FROM dean_hod_assignments WHERE hod_user_id=?', (hod_id,))
        db.execute('DELETE FROM dean_hod_assignments WHERE hod_user_id=?', (hod_id,))
        db.execute('UPDATE users SET is_active=0 WHERE id=?', (hod_id,))
    second = _dean_client(app, 'SD002')
    _form(second)                      # SD002 never had this HOD
    with app.app_context():
        assert db.query('SELECT is_active FROM users WHERE id=?', (hod_id,), one=True)['is_active'] == 0


def test_imported_teacher_can_also_be_hod(monkeypatch):
    from feedback_system.auth import _existing_user
    from feedback_system.import_data import import_timetable
    from feedback_system.photos import _email_in_use
    app = _setup(monkeypatch)
    dean = _dean_client(app, 'SD001')
    data = ([('CSE', 'A', 'CS1', 'Programming', 'SH010', 'Single Hod', 'S001')],
            {'CSE': 'Computer Science'})
    with app.app_context():
        import_timetable(app, 1, '2026-27', raw_data=data)
        teacher = _existing_user('SH010', 'teacher')
        db.execute('UPDATE users SET email=? WHERE id=?', ('single@college.edu', teacher['id']))
        db.get_db().commit()
    _form(dean, official_email='d1@college.edu')  # someone else's email
    with app.app_context():
        assert not _existing_user('SH010', 'hod')
    assert _form(dean).status_code == 302
    _form(dean)
    with app.app_context():
        hod = _existing_user('SH010', 'hod')
        assert hod and hod['id'] != teacher['id']
        assert hod['password_hash'] != teacher['password_hash']
        assert _existing_user('SH010', 'teacher')['password_hash'] == teacher['password_hash']
        assert not _email_in_use('single@college.edu', teacher['id'])
        assert _email_in_use('d1@college.edu', teacher['id'])
        assert len(db.query("SELECT id FROM users WHERE emp_code='SH010'")) == 2
        assert db.query('SELECT 1 FROM dean_hod_assignments WHERE hod_user_id=?', (hod['id'],))
        import_timetable(app, 2, '2026-27', raw_data=data)
        assert [r[0] for r in db.query('SELECT teacher_user_id FROM class_sessions')] == [teacher['id']] * 2
    _remove_hod(dean, hod['id'])
    with app.app_context():
        assert not _existing_user('SH010', 'hod')
        assert _existing_user('SH010', 'teacher')['password_hash'] == teacher['password_hash']
        assert [r[0] for r in db.query('SELECT teacher_user_id FROM class_sessions')] == [teacher['id']] * 2
    _form(dean)
    with app.app_context():
        assert _existing_user('SH010', 'hod')['id'] != hod['id']



def test_csv_accepts_teacher_without_email_and_rejects_other_email_owner(monkeypatch):
    from test_dean_school_import import _post_csv, DEAN_URL
    app = _setup(monkeypatch)
    dean = _dean_client(app, 'SD001')
    with app.app_context():
        db.execute("INSERT INTO users(role,username,emp_code,name,password_hash) "
                   "VALUES('teacher','SH010','SH010','Single Hod','unused')")
        db.get_db().commit()
    for email in ('d1@college.edu', 'single@college.edu'):
        _post_csv(dean, DEAN_URL,
                  'employee_id,full_name,official_email,designation,department_codes,active\n'
                  f'SH010,Single Hod,{email},Head,CSE,1\n', '/dean/hods')
        with app.app_context():
            hod = db.query("SELECT email FROM users WHERE role='hod' AND emp_code='SH010'", one=True)
            assert (hod['email'] if hod else None) == (None if email.startswith('d1') else email)


def test_hod_delete_failure_restores_assignment(monkeypatch):
    from feedback_system import admin
    app = _setup(monkeypatch)
    dean = _dean_client(app, 'SD001')
    _form(dean)
    with app.app_context():
        uid = db.query("SELECT id FROM users WHERE emp_code='SH010'", one=True)['id']

    def fail(conn, uid):
        conn.execute('DELETE FROM user_department_scopes WHERE user_id=?', (uid,))
        raise RuntimeError('simulated failure')

    monkeypatch.setattr(admin, '_delete_staff_account', fail)
    _remove_hod(dean, uid)
    with app.app_context():
        assert db.query('SELECT 1 FROM dean_hod_assignments WHERE hod_user_id=?', (uid,))
        assert db.query('SELECT 1 FROM user_department_scopes WHERE user_id=?', (uid,))
        assert not db.query('SELECT 1 FROM dean_hod_exclusions WHERE hod_user_id=?', (uid,))


def test_hod_without_direct_dean_scope_is_only_unlinked(monkeypatch):
    app = _setup(monkeypatch)
    dean = _dean_client(app, 'SD001')
    _form(dean)
    with app.app_context():
        uid = db.query("SELECT id FROM users WHERE emp_code='SH010'", one=True)['id']
        db.execute("DELETE FROM user_department_scopes WHERE user_id IN "
                   "(SELECT id FROM users WHERE emp_code='SD001')")
    _remove_hod(dean, uid)
    with app.app_context():
        assert db.query('SELECT 1 FROM users WHERE id=? AND is_active=1', (uid,))
        assert not db.query('SELECT 1 FROM dean_hod_assignments WHERE hod_user_id=?', (uid,))
