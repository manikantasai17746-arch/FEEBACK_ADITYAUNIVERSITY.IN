"""Every signed-in role gets the separate, highlighted Logout button in the top bar."""
import pytest

from feedback_system import db as db_module
from feedback_system.security import hash_password
from helpers import login_as_test_user

PAGES = {'student': '/student/', 'hod': '/hod/', 'dean': '/dean/', 'admin': '/admin/'}


@pytest.fixture(scope='module')
def people(app):
    with app.app_context():
        for role, code in (('student', 'LGT-S1'), ('hod', 'LGT-H1'), ('dean', 'LGT-D1')):
            db_module.execute(
                """INSERT INTO users(role, username, emp_code, roll, name, email, password_hash,
                                     is_active, onboarding_complete)
                   VALUES(?,?,?,?,?,?,?,1,1)""",
                (role, code, code, code if role == 'student' else None, code,
                 f'{code.lower()}@t.edu', hash_password('pass12345')))
    return {'student': 'LGT-S1', 'hod': 'LGT-H1', 'dean': 'LGT-D1', 'admin': 'admin@college.edu'}


@pytest.mark.parametrize('role', sorted(PAGES))
def test_logout_is_a_highlighted_button_for_every_role(app, people, role):
    client = login_as_test_user(app.test_client(), role, people[role])
    html = client.get(PAGES[role]).get_data(as_text=True)
    assert 'nav-user nav-logout' in html and 'logout-icon' in html
    assert 'css/logout-button' in html
    assert '>Logout' in html and '/logout' in html
