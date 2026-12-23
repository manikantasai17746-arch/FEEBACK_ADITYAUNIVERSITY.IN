import re

from feedback_system import db, services
from helpers import login


def test_empty_scope_counts_nothing(app):
    with app.app_context():
        assert set(services.dashboard_stats([]).values()) == {0}
        assert services.list_forms({'branch_ids': []}) == []


def test_dean_and_department_narrow_the_dashboard(app):
    with app.app_context():
        for code in ('FILTA', 'FILTB'):
            db.execute('INSERT INTO branches(code, name) VALUES(?,?)', (code, code))
        a = db.query("SELECT id FROM branches WHERE code='FILTA'", one=True)['id']
        db.execute("""INSERT INTO users(role, username, name, emp_code, password_hash)
                      VALUES('dean','fdean','Filter Dean','FDEAN','x')""")
        dean = db.query("SELECT id FROM users WHERE emp_code='FDEAN'", one=True)['id']
        db.execute('INSERT INTO user_department_scopes(user_id, branch_id) VALUES(?,?)', (dean, a))
    client = app.test_client()
    login(client, '/admin/login', {'email': 'admin@college.edu', 'password': 'admin123'})
    page = client.get(f'/admin/?dean_id={dean}').get_data(as_text=True)
    picker = page.split('id="d_dept"')[1].split('</select>')[0]
    assert 'FILTA' in picker and 'FILTB' not in picker
    page = client.get(f'/admin/?dean_id={dean}&branch_id={a}').get_data(as_text=True)
    assert 'Showing: Filter Dean · FILTA' in page
    assert client.get('/admin/').status_code == 200


def test_quick_actions_follow_department_and_reset_clears_it(app):
    with app.app_context():
        for code in ('QAA', 'QAB'):
            db.execute('INSERT INTO branches(code, name) VALUES(?,?)', (code, code))
        a = db.query("SELECT id FROM branches WHERE code='QAA'", one=True)['id']
    client = app.test_client()
    login(client, '/admin/login', {'email': 'admin@college.edu', 'password': 'admin123'})
    page = client.get(f'/admin/?branch_id={a}').get_data(as_text=True)
    for path in ('/admin/students', '/admin/forms', '/admin/tracking', '/admin/results',
                 '/admin/subjects', '/admin/teachers',
                 '/admin/forms/new'):
        assert f'href="{path}?branch_id={a}"' in page, path
    header, actions = page.split('Quick Actions', 1)
    assert 'href="/admin/photos"' not in header
    assert actions.count('href="/admin/photos"') == 1
    assert client.get('/admin/photos').status_code == 200
    # Reset (no params): links are plain again.
    plain = client.get('/admin/').get_data(as_text=True)
    links = ' '.join(re.findall(r'href="[^"]*"', plain.split('Quick Actions')[1]))
    assert 'branch_id=' not in links
    assert '/admin/forms/bulk' not in actions and '/admin/forms/bulk' not in links
    assert '/admin/forms/bulk' in client.get('/admin/forms').text


def test_subjects_and_teachers_narrow_by_branch(app):
    with app.app_context():
        rows = services.teachers_list(branch_id=-1)
        assert rows == []
        assert services.subjects_list(branch_id=-1) == []
    client = app.test_client()
    login(client, '/admin/login', {'email': 'admin@college.edu', 'password': 'admin123'})
    assert client.get('/admin/subjects?branch_id=-1').status_code == 200
    assert client.get('/admin/teachers?branch_id=-1').status_code == 200


def test_picking_a_dean_reloads_the_department_list(app):
    client = app.test_client()
    login(client, '/admin/login', {'email': 'admin@college.edu', 'password': 'admin123'})
    page = client.get('/admin/').get_data(as_text=True)
    assert "getElementById('d_dean').addEventListener('change'" in page
