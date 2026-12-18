"""Dean Overview Quick Actions open each page on its own (full page), never inline in the Overview."""
import os
import re
import tempfile

import pytest

from feedback_system import create_app
from feedback_system import db as db_module
from feedback_system.security import hash_password
from helpers import login


@pytest.fixture(scope='module')
def app():
    tmpdir = tempfile.mkdtemp(prefix='ffs-deanqa-')
    app = create_app({
        'TESTING': True, 'DATABASE': os.path.join(tmpdir, 'test.db'),
        'DATABASE_URL': None, 'SECRET_KEY': 'test-secret-dean-qa',
        'AUTO_IMPORT': False, 'ADMIN_EMAIL': 'admin@college.edu',
        'ADMIN_PASSWORD': 'admin123', 'REQUIRE_ACCOUNT_SETUP': False,
    })
    with app.app_context():
        db_module.execute(
            """INSERT INTO users(role, username, emp_code, name, email, password_hash,
                                 is_active, onboarding_complete)
               VALUES('dean','DQA1','DQA1','Dean QA','dqa1@t.edu',?,1,1)""",
            (hash_password('pass12345'),))
    return app


@pytest.fixture()
def dean_client(app):
    c = app.test_client()
    assert login(c, '/dean/login', {'emp_code': 'DQA1', 'password': 'pass12345'}).status_code == 302
    return c


def test_four_actions_are_plain_links_to_full_pages(dean_client):
    html = dean_client.get('/dean/').get_data(as_text=True)
    nav = re.search(r'<nav class="dd-shortcuts"[^>]*>(.*?)</nav>', html, re.S)
    assert nav, 'quick-action nav must exist'
    hrefs = re.findall(r'<a href="([^"]+)"', nav.group(1))
    assert hrefs == ['/dean/performance', '/dean/teacher-reports',
                     '/dean/publication', '/dean/student-complaints']


def test_overview_has_no_inline_panel_or_inline_script(dean_client):
    html = dean_client.get('/dean/').get_data(as_text=True)
    assert 'ddQuickPanel' not in html
    assert 'data-qa-body' not in html and 'data-quick-actions' not in html
    assert 'js/dean_quick_actions.js' not in html
    assert dean_client.get('/static/js/dean_quick_actions.js').status_code == 404


@pytest.mark.parametrize('path', ['/dean/performance', '/dean/teacher-reports',
                                  '/dean/publication', '/dean/student-complaints'])
def test_each_action_opens_as_its_own_full_page(dean_client, path):
    r = dean_client.get(path)
    assert r.status_code == 200
    page = r.get_data(as_text=True)
    assert 'main class="container"' in page
    assert 'class="topbar' in page or 'topbar' in page      # full layout with navigation


def test_standalone_pages_load_their_own_scripts(dean_client):
    perf = dean_client.get('/dean/performance').text
    for script in ('dean_performance_filters', 'dean-performance',
                   'band_scope_picker', 'band_excel_picker'):
        assert f'js/{script}.js' in perf
    reports = dean_client.get('/dean/teacher-reports').text
    assert 'css/dean_teacher_reports.css' in reports
    for script in ('dean_teacher_reports', 'faculty_excel_picker'):
        assert f'js/{script}.js' in reports
    assert 'js/dean_release.js' in dean_client.get('/dean/publication').text
    suggestions = dean_client.get('/dean/student-complaints').text
    for script in ('multiselect', 'complaints_excel_picker', 'complaints_bulk'):
        assert f'js/{script}.js' in suggestions
    for element in ('complaint-excel-dialog', 'complaint-cat-items', 'complaint-preview-data'):
        assert f'id="{element}"' in suggestions


@pytest.mark.parametrize('path', ['/dean/performance', '/dean/teacher-reports',
                                  '/dean/publication', '/dean/student-complaints'])
def test_each_action_page_has_back_to_overview_button(dean_client, path):
    html = dean_client.get(path).get_data(as_text=True)
    assert html.count('class="dz-back"') == 1
    assert html.index('class="dz-back"') < html.index('<h1')
    assert re.search(r'<a class="dz-back" href="/dean/">.*?Back to Overview</a>', html, re.S)


def test_teacher_reports_back_button_is_outside_the_title_and_actions(dean_client):
    html = dean_client.get('/dean/teacher-reports').get_data(as_text=True)
    bar = re.search(r'<div class="trp-titlebar">(.*?)</div>', html, re.S)
    assert bar and 'Teacher Reports' in bar.group(1) and 'Back to Overview' not in bar.group(1)
    actions = re.search(r'<div class="trp-actions">(.*?)</div>', html, re.S)
    assert actions and 'Back to Overview' not in actions.group(1)


def test_dashboard_has_quick_actions_and_no_hod_publication_monitoring(dean_client):
    html = dean_client.get('/dean/').get_data(as_text=True)
    assert html.count('Quick Actions') == 1
    assert 'class="dd-shortcuts"' in html
    assert 'HOD Publication Monitoring' not in html


def test_action_tracker_keeps_only_main_navigation(dean_client):
    response = dean_client.get('/dean/actions')
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert '<h1>Improvement Action Tracker</h1>' in html
    assert '<nav class="subnav">' not in html
    assert 'href="/dean/">Overview</a>' in html
    assert 'Logout' in html
    for label in ('Send review requests by score', 'Request feedback form', 'New action'):
        assert label in html
