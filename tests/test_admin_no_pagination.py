"""Admin lists show every record on one page (no Prev / Next)."""
from feedback_system import db
from test_photo_import_no_limit import _admin, _app


def test_admin_lists_show_all_records():
    app = _app()
    with app.app_context():
        for i in range(1, 61):
            for role, tag in (('teacher', 'TEA'), ('student', 'STU')):
                code = f'{tag}{i:03d}'
                db.execute(
                    "INSERT INTO users(role, username, emp_code, roll, name, password_hash) "
                    "VALUES(?,?,?,?,?,'x')",
                    (role, code, code if role == 'teacher' else None,
                     code if role == 'student' else None, code))
            db.execute("INSERT INTO audit_log(action) VALUES(?)", (f'test.row{i:03d}',))
    c = _admin(app)
    for url, last in (('/admin/teachers', 'TEA060'), ('/admin/students', 'STU060'),
                      ('/admin/photos', 'TEA060'), ('/admin/audit', 'test.row001'),
                      ('/admin/forms', '</html>')):
        r = c.get(url)
        assert r.status_code == 200, url
        html = r.get_data(as_text=True)
        assert 'id="portal-navigation"' in html, url
        assert 'admin-section-nav' not in html, url
        assert last in html, url
        assert 'class="pagination"' not in html, url
