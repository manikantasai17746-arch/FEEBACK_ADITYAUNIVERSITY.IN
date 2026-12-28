import re

from helpers import login


def test_admin_menu_has_no_performance_students_teachers_or_import(app):
    client = app.test_client()
    login(client, '/admin/login', {'email': 'admin@college.edu', 'password': 'admin123'})
    page = client.get('/admin/').get_data(as_text=True)
    nav = re.search(r'<nav class="topnav".*?</nav>', page, re.S).group(0)
    labels = re.findall(r'<a[^>]*>([^<]+)</a>', nav)
    assert labels[:5] == ['Dashboard', 'Forms', 'Tracking', 'Student e-mails', 'Suggestions to Management']
    for gone in ('Faculty Performance', 'Students', 'Teachers', 'Import'):
        assert gone not in labels


def test_menu_order_work_links_then_account_links_then_tools_then_logout(app):
    client = app.test_client()
    login(client, '/admin/login', {'email': 'admin@college.edu', 'password': 'admin123'})
    page = client.get('/admin/').get_data(as_text=True)
    nav = re.search(r'<nav class="topnav".*?</nav>', page, re.S).group(0)
    order = [nav.index(x) for x in ('>Dashboard<', '>Forms<', '>Tracking<', '>Suggestions to Management<',
                                    'nav-account nav-account-start', 'nav-account', 'a11y-bar', 'logout-form')]
    assert order == sorted(order)
    for label in ('Recovery emails', 'Password', 'Security'):
        assert re.search(r'class="nav-account[^"]*"[^>]*>' + label + '<', nav), label


def test_dashboard_no_longer_lists_recent_forms_or_awaiting_publication(app):
    client = app.test_client()
    login(client, '/admin/login', {'email': 'admin@college.edu', 'password': 'admin123'})
    page = client.get('/admin/').get_data(as_text=True)
    assert 'Admin Dashboard' in page and 'Quick Actions' in page
    assert 'Recent forms' not in page and 'Awaiting result publication' not in page
