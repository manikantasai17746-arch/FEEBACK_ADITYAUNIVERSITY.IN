"""A Dean can save from the two university-wide tools."""
import re

from feedback_system import db
from test_dean_performance_interactions import _login, _user
from test_semester_lifecycle import app, load, term  # noqa: F401


def test_dean_publishes_archives_and_restores(app):
    load(app, 3, '2026-27', [('CSE-A', 'C1', 'T1', 'R1')])
    with app.app_context():
        _user('dean', 'ARCHDEAN', 'Archive Dean')
        db.execute('INSERT INTO user_department_scopes(user_id, branch_id) '
                   'SELECT u.id, b.id FROM users u, branches b WHERE u.emp_code=? OR u.username=?',
                   ('ARCHDEAN', 'ARCHDEAN'))
    token_of_term = term(app, 3, '2026-27')
    c = _login(app, 'ARCHDEAN')
    page = c.get('/admin/question-sets?key=new').get_data(as_text=True)
    csrf = re.search(r'name="_csrf" value="([^"]+)"', page)[1]
    r = c.post('/admin/question-sets', data={'_csrf': csrf, 'key': 'new', 'name': 'Dean set',
               'category': 'all', 'revision': 0, 'ratings': 'Is it clear?', 'comments': ''})
    assert r.status_code == 302, r.status_code
    r = c.post('/admin/semesters/archive', follow_redirects=True,
               data={'_csrf': csrf, 'term': token_of_term, 'acknowledge': '1'})
    assert 'Archived:' in r.get_data(as_text=True)
    r = c.post('/admin/semesters/restore', follow_redirects=True,
               data={'_csrf': csrf, 'term': token_of_term, 'reason': 'test'})
    assert 'active again' in r.get_data(as_text=True)
    assert c.get(f'/admin/semesters/{token_of_term}/delete').status_code == 200
