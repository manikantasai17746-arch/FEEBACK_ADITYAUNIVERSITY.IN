"""Deans may use the shared question sets and the semester archive; other roles may not."""
from helpers import login
from test_dean_performance_interactions import _login, app, world  # noqa: F401

PAGES = ('/admin/question-sets', '/admin/semesters')


def test_dean_can_open_both_tools(app, world):
    c = _login(app, 'PDEAN1')
    for url in PAGES:
        assert c.get(url).status_code == 200, url
    home = c.get('/dean/').get_data(as_text=True)
    assert 'Shared question sets' in home and 'Semester archive' in home


def test_other_admin_pages_stay_closed_to_the_dean(app, world):
    c = _login(app, 'PDEAN1')
    for url in ('/admin/', '/admin/teachers', '/admin/students', '/admin/subjects',
                '/admin/semesters/requests'):
        assert c.get(url).status_code == 403, url


def test_hod_is_refused(app, world):
    c = app.test_client()
    assert login(c, '/hod/login', {'emp_code': 'PHODA', 'password': 'pass12345'}).status_code == 302
    for url in PAGES:
        assert c.get(url).status_code == 403, url

