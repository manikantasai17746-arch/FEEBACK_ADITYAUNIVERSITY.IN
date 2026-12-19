from feedback_system import db
from helpers import login


def _admin(app):
    client = app.test_client()
    login(client, '/admin/login', {'email': 'admin@college.edu', 'password': 'admin123'})
    return client


def _seed(app):
    with app.app_context():
        if db.query("SELECT 1 AS x FROM branches WHERE code='APA'", one=True):
            uid = {r['emp_code']: r['id'] for r in db.query(
                "SELECT id, emp_code FROM users WHERE emp_code LIKE 'AP%'")}
            return uid, None, None
        for code in ('APA', 'APB'):
            db.execute('INSERT INTO branches(code, name) VALUES(?,?)', (code, code))
        a = db.query("SELECT id FROM branches WHERE code='APA'", one=True)['id']
        b = db.query("SELECT id FROM branches WHERE code='APB'", one=True)['id']
        for role, emp, name in (('dean', 'APDEAN', 'Perf Dean'), ('hod', 'APHODA', 'Perf HodA'),
                                ('hod', 'APHODB', 'Perf HodB')):
            db.execute("""INSERT INTO users(role, username, name, emp_code, password_hash, is_active)
                          VALUES(?,?,?,?,?,1)""", (role, emp.lower(), name, emp, 'x'))
        uid = {r['emp_code']: r['id'] for r in db.query(
            "SELECT id, emp_code FROM users WHERE emp_code LIKE 'AP%'")}
        db.execute('INSERT INTO user_department_scopes(user_id, branch_id) VALUES(?,?)', (uid['APDEAN'], a))
        db.execute('INSERT INTO user_department_scopes(user_id, branch_id) VALUES(?,?)', (uid['APHODA'], a))
        db.execute('INSERT INTO user_department_scopes(user_id, branch_id) VALUES(?,?)', (uid['APHODB'], b))
        db.execute('INSERT INTO dean_hod_assignments(dean_user_id, hod_user_id) VALUES(?,?)',
                   (uid['APDEAN'], uid['APHODA']))
    return uid, a, b


def test_page_shows_all_filters_and_waits_for_apply(app):
    client = _admin(app)
    page = client.get('/admin/results').get_data(as_text=True)
    for label in ('Dean name', 'HOD name', 'Department', 'Semester', 'Faculty type', 'Phase',
                  'More filters (optional)', 'Academic year', 'Timetable', 'Teacher', 'Subject'):
        assert label in page, label
    assert 'then click Apply to view performance' in page
    assert 'data-performance-results' not in page
    assert 'School name' in page and 'Faculty Performance' in page


def test_dean_filter_narrows_hods_and_departments(app):
    uid, a, b = _seed(app)
    client = _admin(app)
    page = client.get(f"/admin/results?dean_id={uid['APDEAN']}").get_data(as_text=True)
    hods = page.split('name="hod_id"')[1].split('</select>')[0]
    depts = page.split('name="branch_id"')[1].split('</select>')[0]
    assert 'Perf HodA' in hods and 'Perf HodB' not in hods
    assert 'APA' in depts and 'APB' not in depts
    everyone = client.get('/admin/results').get_data(as_text=True)
    assert 'Perf HodA' in everyone and 'Perf HodB' in everyone


def test_apply_with_every_choice_renders_results(app):
    uid, a, b = _seed(app)
    client = _admin(app)
    page = client.get('/admin/results?school_code=all&dean_id=all&hod_id=all&branch_id=all&semester_id=all'
                      '&category=all&phase=all').get_data(as_text=True)
    assert 'data-performance-results' in page
    assert 'Average score / 100' in page
    assert 'Below 75%' in page and 'Above 90%' in page


def test_optional_filters_open_the_section_and_do_not_break(app):
    client = _admin(app)
    page = client.get('/admin/results?school_code=all&dean_id=all&hod_id=all&branch_id=all&semester_id=all'
                      '&category=all&phase=all&subject_code=NOPE&teacher_id=999999').get_data(as_text=True)
    assert '<details class="perf-more" open>' in page
    assert 'No published feedback forms for the selected filters yet' in page


def test_results_page_is_admin_only(app):
    assert app.test_client().get('/admin/results').status_code in (302, 401, 403)


READY = ('school_code=all&dean_id=all&hod_id=all&branch_id=all&semester_id=all'
         '&category=all&phase=all')


def test_school_filter_narrows_deans(app):
    uid, a, b = _seed(app)
    with app.app_context():
        db.execute("UPDATE users SET school_code='APS', school_name='Perf School' WHERE emp_code='APDEAN'")
    client = _admin(app)
    page = client.get('/admin/results').get_data(as_text=True)
    assert 'Perf School' in page.split('name="school_code"')[1].split('</select>')[0]
    page = client.get('/admin/results?school_code=APS').get_data(as_text=True)
    assert 'Perf Dean' in page.split('name="dean_id"')[1].split('</select>')[0]
    hods = page.split('name="hod_id"')[1].split('</select>')[0]
    assert 'Perf HodA' in hods and 'Perf HodB' not in hods


def test_downloads_follow_the_filters(app):
    client = _admin(app)
    for fmt, kind in (('xlsx', 'spreadsheetml'), ('pdf', 'pdf')):
        r = client.get(f'/admin/results/bands/download.{fmt}?{READY}&band=all')
        assert r.status_code == 200 and kind in r.mimetype
    assert client.get(f'/admin/results/bands/download.pdf?school_code=all').status_code == 400
    assert client.get(f'/admin/results/bands/download.csv?{READY}').status_code == 404


def test_result_popup_unknown_teacher_is_404(app):
    assert _admin(app).get('/admin/results/faculty/999999').status_code == 404
