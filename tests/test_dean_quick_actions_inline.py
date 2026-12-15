"""Dean Overview Quick Actions: link fallback + inline panel markup + script wiring."""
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


def test_four_actions_are_links_with_a_hidden_panel(dean_client):
    html = dean_client.get('/dean/').get_data(as_text=True)
    nav = re.search(r'<nav class="dd-shortcuts"[^>]*data-quick-actions[^>]*>(.*?)</nav>', html, re.S)
    assert nav, 'quick-action nav must be marked for the inline script'
    hrefs = re.findall(r'<a href="([^"]+)"', nav.group(1))
    assert hrefs == ['/dean/performance', '/dean/teacher-reports',
                     '/dean/publication', '/dean/student-complaints']
    panel = re.search(r'<section id="ddQuickPanel"[^>]*>', html)
    assert panel and ' hidden' in panel.group(0)
    assert 'data-qa-close' in html and 'data-qa-body' in html and 'data-qa-title' in html
    assert 'js/dean_quick_actions.js' in html


@pytest.mark.parametrize('path', ['/dean/performance', '/dean/teacher-reports',
                                  '/dean/publication', '/dean/student-complaints'])
def test_each_target_page_has_the_container_the_panel_extracts(dean_client, path):
    r = dean_client.get(path)
    assert r.status_code == 200
    assert 'main class="container"' in r.get_data(as_text=True)


def test_script_and_styles_are_served(dean_client):
    assert dean_client.get('/static/js/dean_quick_actions.js').status_code == 200
    css = dean_client.get('/static/css/dean-theme.css').get_data(as_text=True)
    assert '.dd-shortcuts a.is-active' in css and '.dd-qa-panel' in css


def test_script_never_loops_on_a_node_that_importnode_leaves_in_place(dean_client):
    """Regression: `while (main.firstChild) importNode(main.firstChild)` never ends
    (importNode copies, it does not move) and froze the tab on 'Loading…'."""
    js = dean_client.get('/static/js/dean_quick_actions.js').get_data(as_text=True)
    assert not re.search(r'while\s*\(\s*\w+\.firstChild\s*\)', js)
    assert 'childNodes' in js


def test_overview_supplies_performance_controls(dean_client):
    html = dean_client.get('/dean/').text
    assert 'data-performance-url="/dean/performance"' in html
    assert html.count('id="rm-overlay"') == 1
    for script in ('dean_performance_filters', 'dean-performance', 'band_scope_picker', 'band_excel_picker'):
        assert f'js/{script}.js' in html


def test_overview_supplies_report_and_suggestion_controls(dean_client):
    html = dean_client.get('/dean/').text
    assert 'css/dean_teacher_reports.css' in html
    for script in ('dean_teacher_reports', 'faculty_excel_picker', 'dean_release',
                   'multiselect', 'complaints_excel_picker', 'complaints_bulk'):
        assert f'js/{script}.js' in html
    suggestions = dean_client.get('/dean/student-complaints').text.split('</main>')[0]
    for element in ('complaint-excel-dialog', 'complaint-cat-items', 'complaint-preview-data'):
        assert f'id="{element}"' in suggestions
