"""Shared pytest fixtures.

A single throwaway database is built for the session (which triggers the real
timetable import), then reused by the tests. Each test creates its own feedback
forms so tests do not interfere.
"""
import os
import tempfile

import pytest

from feedback_system import DEFAULT_XLSX, create_app

from helpers import sample_timetable, login


@pytest.fixture(autouse=True)
def _public_teacher_pages_on(monkeypatch):
    """The public teacher pages are switched off in production. The existing tests cover the
    dormant code, so they run with the master switch on; tests/test_teacher_public_pages_off.py
    checks the default."""
    from feedback_system import teacher_report
    monkeypatch.setattr(teacher_report, 'PUBLIC_PAGES_ENABLED', True)


@pytest.fixture(scope='session')
def app():
    tmpdir = tempfile.mkdtemp(prefix='ffs-test-')
    workbook = os.environ.get('FEEDBACK_XLSX') or DEFAULT_XLSX
    synthetic = not os.path.isfile(workbook)
    application = create_app({
        'TESTING': True,
        'DATABASE': os.path.join(tmpdir, 'test.db'),
        'DATABASE_URL': None,  # force SQLite even if the shell exports one
        'SECRET_KEY': 'test-secret-key',
        'AUTO_IMPORT': True,
        'XLSX_PATH': sample_timetable(tmpdir) if synthetic else workbook,
        'TEST_SYNTHETIC_TIMETABLE': synthetic,
        'ADMIN_EMAIL': 'admin@college.edu',
        'ADMIN_PASSWORD': 'admin123',
        'DEFAULT_TEACHER_PASSWORD': 'teacher@123',
        'DEFAULT_STUDENT_PASSWORD': 'student@123',
        'LOGIN_MAX_ATTEMPTS': 50,
        # The first-login gate is exercised in tests/test_account_setup.py; the
        # rest of the suite logs in as many users and skips it.
        'REQUIRE_ACCOUNT_SETUP': False,
        # TEST-ONLY Fernet key for the student authenticator. Not a secret.
        'TOTP_ENCRYPTION_KEY': 'slFqyvDkoDYXvVZAqiTyPsKcY1ekJ684A0nVc5i4JME=',
    })
    yield application


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def admin(client):
    r = login(client, '/admin/login', {'email': 'admin@college.edu', 'password': 'admin123'})
    assert r.status_code == 302
    return client


@pytest.fixture()
def teacher():
    pytest.skip('Teacher portal access is intentionally disabled.')
