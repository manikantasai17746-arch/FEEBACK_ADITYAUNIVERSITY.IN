from datetime import datetime, timedelta

from feedback_system import db, form_open_mail
from helpers import get_csrf, login_as_test_user
from test_semester_lifecycle import app
from test_hod_feedback_department import KINDS, seed_departments, _user, _create_body


def test_department_wizards(app, monkeypatch):
    monkeypatch.setattr(form_open_mail, 'notify_opened', lambda ids: {})
    w = seed_departments(app)
    with app.app_context():
        dean = _user('dean', 'DEANX')
        db.execute('INSERT INTO dean_hod_assignments(dean_user_id,hod_user_id) VALUES(?,?)',
                   (dean, w['hod']))
    client = app.test_client()
    login_as_test_user(client, 'admin', 'admin@college.edu')
    path = '/admin/forms/new'
    first = client.get(path).text
    assert 'DEANX' in first and 'Dr. Two Departments' not in first and 'Feedback target mode' not in first
    path += f'?dean_id={dean}'
    second = client.get(path).text
    assert 'Dr. Two Departments' in second and 'Dr. One Department' not in second
    assert client.get(path + f"&hod_id={w['hod1']}").status_code == 403
    path += f"&hod_id={w['hod']}"
    third = client.get(path).text
    assert 'CSE Dept' in third and 'EEE Dept' not in third
    cards = client.get(path + f"&department_id={w['CSE']}").text
    base = f"/admin/forms/department/{dean}/{w['hod']}/{w['CSE']}"
    headers = {'X-CSRF-Token': get_csrf(cards)}
    for kind, routes in KINDS.items():
        page, listing, preview, create = [url.replace('/hod/feedback', base) for url in routes[1:5]]
        assert page in cards
        html = client.get(page).text
        assert 'id="hfAuth" checked' in html and listing in html and preview in html and create in html
        assert 'Change on Overview' not in html and 'id="hfEditSets"' not in html
        response = client.get(listing)
        assert 'S-CSE' in response.text and 'S-MECH' not in response.text
        body = _create_body(w, kind, ['CSE'], publish=True,
                            deadline_at=(datetime.now() + timedelta(days=3)).strftime('%Y-%m-%dT%H:%M'),
                            question_set_id='shared-lab' if kind == 'lab' else 'shared-phase1')
        assert client.get(preview, query_string={routes[5]: body[routes[6]][0]}).json['ok']
        assert client.post(create, json=body).status_code >= 400
        wrong = _create_body(w, kind, ['MECH'])
        assert client.post(create, json=wrong, headers=headers).status_code in (400, 403)
        result = client.post(create, json=body, headers=headers)
        assert result.status_code == 200, result.text
        assert result.json['created'][0]['published']
    with app.app_context():
        rows = db.query('SELECT f.branch_id,u.role FROM feedback_forms f JOIN users u ON u.id=f.created_by')
        assert len(rows) == 3 and all(r['branch_id'] == w['CSE'] and r['role'] == 'admin' for r in rows)
        db.execute('DELETE FROM dean_hod_assignments WHERE dean_user_id=?', (dean,))
    assert client.get(listing).status_code == 403
    assert client.post(create, json=body, headers=headers).status_code == 403
