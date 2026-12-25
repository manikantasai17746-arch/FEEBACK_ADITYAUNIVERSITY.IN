"""The back-to-top button script is loaded on the shared layout and the public pages."""
import os

from helpers import login


def test_script_exists_and_marks_itself():
    path = os.path.join(os.path.dirname(__file__), '..', 'feedback_system', 'static', 'js',
                        'back-to-top.js')
    src = open(path, encoding='utf-8').read()
    assert 'Back to top' in src and 'Go to bottom' in src and 'scrollTo' in src and 'prefers-reduced-motion' in src


def test_landing_and_logged_in_pages_load_it(app):
    c = app.test_client()
    assert 'js/back-to-top.js' in c.get('/').get_data(as_text=True)
    admin = app.test_client()
    assert login(admin, '/admin/login', {'email': 'admin@college.edu',
                                         'password': 'admin123'}).status_code == 302
    assert 'js/back-to-top.js' in admin.get('/admin/').get_data(as_text=True)
