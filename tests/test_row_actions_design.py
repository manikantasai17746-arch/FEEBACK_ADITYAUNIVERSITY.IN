"""Edit / View / Timetable + "More" menus share one design (static/css/row-actions.css)."""
from feedback_system import db
from test_admin_students_ui import _admin, _app
from test_dean_add_one_hod import _form
from test_dean_school_import import _dean_client, _setup


def test_student_list_uses_shared_row_actions():
    app = _app()
    client = _admin(app)
    with app.app_context():
        db.execute_returning_id(
            "INSERT INTO users(role,username,roll,name,password_hash) "
            "VALUES('student','demo','26B11BC001','Demo','x')")
    page = client.get('/admin/students').text
    assert 'css/row-actions.css' in page and 'js/row-actions.js' in page
    assert 'class="ra-btn ra-primary"' in page and '>Timetable</a>' in page
    assert 'class="ra-btn ra-ghost" aria-label="More actions for 26B11BC001"' in page
    for text in ('TC / remove', 'Clear email', 'Reset authenticator'):
        assert text in page


def test_dean_hod_list_uses_shared_row_actions(monkeypatch):
    app = _setup(monkeypatch)
    dean = _dean_client(app, 'SD001')
    _form(dean)
    page = dean.get('/dean/hods').text
    assert 'css/row-actions.css' in page and 'js/row-actions.js' in page
    assert 'class="ra-btn ra-primary" data-hod-edit' in page          # filled Edit
    assert 'class="ra-more"' in page and 'More ▾' in page
    menu = page.split('class="ra-menu"')[1].split('</details>')[0]
    assert 'data-hod-removal' in menu and 'Remove' in menu             # Remove lives in More


def test_teacher_list_uses_shared_row_actions():
    app = _app()
    client = _admin(app)
    with app.app_context():
        db.execute_returning_id(
            "INSERT INTO users(role,username,emp_code,name,password_hash,is_active) "
            "VALUES('teacher','TR1','TR1','Row Teacher','x',1)")
    page = client.get('/admin/teachers').text
    assert 'css/row-actions.css' in page and 'js/row-actions.js' in page
    assert 'class="ra-btn ra-primary"' in page and '>Assignments</a>' in page
    assert 'class="ra-btn ra-ghost" aria-label="More actions for Row Teacher"' in page
    for text in ('Stats', 'Leave / replace', 'Manage photo'):
        assert text in page
