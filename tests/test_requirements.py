"""Admin feedback requirements and automatic matching to published forms."""
from feedback_system import db, services

from helpers import login
from test_multi_round import _make_round, _session


def _admin_client(client):
    login(client, '/admin/login', {'email': 'admin@college.edu', 'password': 'admin123'})
    return client


def _form_scope(app, fid):
    with app.app_context():
        return db.query('SELECT branch_id, academic_year_id, semester_id FROM feedback_forms '
                        'WHERE id=?', (fid,), one=True)


def test_publish_links_a_matching_requirement(app, client):
    """The admin Requirements page was removed; matching on publish still works."""
    sess = _session(app)
    fid = _make_round(app, sess, 'Req round', status='draft', publish=False)
    with app.app_context():
        db.execute("UPDATE feedback_forms SET subject_code='REQTEST1' WHERE id=?", (fid,))
    sc = _form_scope(app, fid)
    with app.app_context():
        db.execute(
            """INSERT INTO feedback_requirements(title, branch_id, academic_year_id, semester_id,
                   category, subject_code, deadline, status)
               VALUES('Mid-sem feedback', ?, ?, ?, 'main', 'REQTEST1', '2030-01-31', 'required')""",
            (sc['branch_id'], sc['academic_year_id'], sc['semester_id']))
    with app.test_request_context():
        req = db.query("SELECT * FROM feedback_requirements WHERE title='Mid-sem feedback'",
                       one=True)
        assert req and req['matched_form_id'] is None
        services.set_form_status(fid, 'open')
        req = db.query('SELECT matched_form_id FROM feedback_requirements WHERE id=?',
                       (req['id'],), one=True)
        assert req['matched_form_id'] == fid


def test_admin_requirements_page_is_gone(app, client):
    c = _admin_client(client)
    assert c.get('/admin/requirements').status_code == 404
    assert not [r.rule for r in app.url_map.iter_rules() if '/requirements' in r.rule]   # no save/delete/rematch either
    assert b'Feedback requirements' not in c.get('/admin/').data
