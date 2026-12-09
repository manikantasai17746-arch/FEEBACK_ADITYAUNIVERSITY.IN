"""Regression coverage for intentionally retired password sign-in paths."""
import time

import pytest

from feedback_system import create_app, db
from feedback_system.security import hash_password
from helpers import get_csrf


@pytest.fixture()
def app(tmp_path):
    application = create_app({
        'TESTING': True,
        'DATABASE': str(tmp_path / 'disabled-sign-in.db'),
        'DATABASE_URL': None,
        'AUTO_IMPORT': False,
        'SECRET_KEY': 'test-disabled-sign-in',
        'ADMIN_EMAIL': 'admin@college.edu',
        'ADMIN_PASSWORD': 'admin123',
        'REQUIRE_ACCOUNT_SETUP': False,
    })
    with application.app_context():
        db.execute(
            """INSERT INTO users(role, username, emp_code, name, password_hash, is_active)
               VALUES('teacher', 'T1', 'T1', 'Test Teacher', ?, 1)""",
            (hash_password('teacher-password'),))
        db.execute(
            """INSERT INTO users(role, username, roll, name, password_hash, is_active)
               VALUES('student', 'S1', 'S1', 'Test Student', ?, 1)""",
            (hash_password('student-password'),))
    return application


def test_teacher_password_login_is_retired(app):
    client = app.test_client()
    token = get_csrf(client.get('/').get_data(as_text=True))
    response = client.post('/teacher/login', data={
        'emp_code': 'T1',
        'password': 'teacher-password',
        '_csrf': token,
    })

    assert response.status_code == 302
    assert response.headers['Location'].endswith('/')
    with client.session_transaction() as session:
        assert 'uid' not in session


def test_existing_teacher_session_cannot_open_teacher_portal(app):
    client = app.test_client()
    with app.app_context():
        user_id = db.query(
            "SELECT id FROM users WHERE role='teacher' AND emp_code='T1'", one=True)['id']
    with client.session_transaction() as session:
        session.update(uid=user_id, role='teacher', started=time.time(), last=time.time())

    response = client.get('/teacher/')

    assert response.status_code == 302
    assert '/teacher/login' in response.headers['Location']
    with client.session_transaction() as session:
        assert 'uid' not in session


def test_student_password_login_is_not_used_for_current_sign_in(app):
    client = app.test_client()
    token = get_csrf(client.get('/student/login').get_data(as_text=True))
    response = client.post('/student/login', data={
        'roll': 'S1',
        'password': 'student-password',
        '_csrf': token,
    })

    assert response.status_code == 302
    assert '/student/login' in response.headers['Location']
    with client.session_transaction() as session:
        assert 'uid' not in session
