"""Deans may use the shared question sets and the semester archive; other roles may not."""
from helpers import login
from test_dean_performance_interactions import _login, app, world  # noqa: F401

PAGES = ('/admin/question-sets', '/admin/semesters')


def test_dean_can_open_both_tools(app, world):
    c = _login(app, 'PDEAN1')
    for url in PAGES:
        assert c.get(url).status_code == 200, url
    assert '/dean/admin-tools' in c.get('/dean/').get_data(as_text=True)     # the top tab
    page = c.get('/dean/admin-tools').get_data(as_text=True)
    assert 'Shared question sets' in page and 'Semester archive' in page


def test_other_admin_pages_stay_closed_to_the_dean(app, world):
    c = _login(app, 'PDEAN1')
    for url in ('/admin/', '/admin/teachers', '/admin/students', '/admin/subjects',
                '/admin/semesters/requests'):
        assert c.get(url).status_code == 403, url


def test_hod_is_refused(app, world):
    c = app.test_client()
    assert login(c, '/hod/login', {'emp_code': 'PHODA', 'password': 'pass12345'}).status_code == 302
    for url in PAGES + ('/dean/admin-tools',):
        assert c.get(url).status_code == 403, url



def test_dean_question_edits_stay_inside_their_departments(app, world):
    from feedback_system import db, services
    c = _login(app, 'PDEAN1')
    with app.app_context():
        dean = db.query("SELECT id FROM users WHERE username='PDEAN1' OR emp_code='PDEAN1'", one=True)['id']
        before = services.shared_question_sets()[0]['questions'][0]['text']
    from helpers import get_csrf
    page = c.get('/admin/question-sets?key=shared-phase1').get_data(as_text=True)
    r = c.post('/admin/question-sets', data={'_csrf': get_csrf(page), 'key': 'shared-phase1',
               'revision': '0', 'ratings': 'Dean only question', 'comments': ''})
    assert r.status_code == 302
    assert 'Dean only question' in c.get('/admin/question-sets?key=shared-phase1').get_data(as_text=True)
    with app.app_context():
        # the university-wide set is untouched; the change is stored under this Dean only
        assert services.shared_question_sets()[0]['questions'][0]['text'] == before
        assert [r['set_key'] for r in db.query('SELECT set_key FROM shared_question_sets')] == [
            f'dean:{dean}:shared-phase1']


def test_dean_cannot_touch_another_departments_semester(app, world):
    from helpers import get_csrf
    c = _login(app, 'PDEAN1')
    token = get_csrf(c.get('/admin/question-sets').get_data(as_text=True))
    assert c.get('/admin/semesters/1-1-9999/delete').status_code == 403
    for url, data in (('/admin/semesters/archive', {'term': '1-1-9999'}),
                      ('/admin/semesters/restore', {'term': '1-1-9999'})):
        assert c.post(url, data={'_csrf': token, **data}).status_code == 403, url
