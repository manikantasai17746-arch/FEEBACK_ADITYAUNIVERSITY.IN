"""The public teacher pages (/teacher-report, /teacher-pending) are off by default."""
import pytest

from feedback_system import teacher_report
from test_hod_department_selector import _client, app, world  # noqa: F401


@pytest.fixture()
def pages_off(monkeypatch):
    monkeypatch.setattr(teacher_report, 'PUBLIC_PAGES_ENABLED', False)


@pytest.mark.parametrize('path', ['/teacher-report', '/teacher-pending'])
def test_public_pages_refuse_everyone(app, pages_off, path):
    c = app.test_client()
    page = c.get(path)
    assert page.status_code == 403
    assert b'no longer available' in page.data
    posted = c.post(path, data={'emp_code': 'ANY', 'access_code': 'ANY-CODE'})
    assert posted.status_code in (400, 403)      # refused before any Emp ID or code is checked
    assert b'no longer available' in c.get(path).data


def test_hod_teacher_reports_page_hides_the_teacher_link(app, world, pages_off):
    page = _client(app, 'HODX').get('/hod/teacher-reports')
    assert page.status_code == 200
    text = page.get_data(as_text=True)
    assert 'Teacher report link' not in text and 'id="trp-url"' not in text
    assert 'Allow teacher downloads' not in text


def test_hod_page_shows_the_link_card_when_switched_on(app, world, monkeypatch):
    monkeypatch.setattr(teacher_report, 'PUBLIC_PAGES_ENABLED', True)
    text = _client(app, 'HODX').get('/hod/teacher-reports').get_data(as_text=True)
    assert 'Teacher report link' in text
