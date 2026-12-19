import re

from helpers import login


def test_admin_menu_has_no_performance_students_teachers_or_import(app):
    client = app.test_client()
    login(client, '/admin/login', {'email': 'admin@college.edu', 'password': 'admin123'})
    page = client.get('/admin/dashboard', follow_redirects=True).get_data(as_text=True)
    nav = re.search(r'<nav class="topnav".*?</nav>', page, re.S).group(0)
    labels = re.findall(r'<a[^>]*>([^<]+)</a>', nav)
    assert labels[:4] == ['Dashboard', 'Forms', 'Tracking', 'Suggestions to Management']
    for gone in ('Faculty Performance', 'Students', 'Teachers', 'Import'):
        assert gone not in labels
