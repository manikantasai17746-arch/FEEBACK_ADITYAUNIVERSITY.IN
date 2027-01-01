"""An HOD who teaches has one email for HOD matters and another for class matters."""
import pytest

from feedback_system import db
from feedback_system.teacher_master import InvalidWorkbook, import_teachers
from test_dean_add_one_hod import _form
from test_dean_school_import import _dean_client, _setup


def _record(code, email):
    return (2, code, 'Single Hod', 'Professor', email, None)


def _emails():
    rows = db.query("SELECT role, email FROM users WHERE emp_code='SH010'")
    return {r['role']: r['email'] for r in rows}


def test_admin_adds_teacher_record_for_existing_hod(monkeypatch):
    app = _setup(monkeypatch)
    _form(_dean_client(app, 'SD001'))
    with app.app_context():
        assert import_teachers([_record('SH010', 'classes@college.edu')], 1) == (1, 0, 0)
        assert _emails() == {'hod': 'single@college.edu', 'teacher': 'classes@college.edu'}


def test_dean_adds_hod_with_email_different_from_class_email(monkeypatch):
    app = _setup(monkeypatch)
    dean = _dean_client(app, 'SD001')
    with app.app_context():
        import_teachers([_record('SH010', 'classes@college.edu')], 1)
    _form(dean)
    with app.app_context():
        assert _emails() == {'hod': 'single@college.edu', 'teacher': 'classes@college.edu'}


def test_class_email_of_someone_else_is_still_rejected(monkeypatch):
    app = _setup(monkeypatch)
    _form(_dean_client(app, 'SD001'))
    with app.app_context():
        for record in (_record('SH010', 'd1@college.edu'), _record('SD001', 'new@college.edu')):
            with pytest.raises(InvalidWorkbook):
                import_teachers([record], 1)
        assert _emails() == {'hod': 'single@college.edu'}
