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
