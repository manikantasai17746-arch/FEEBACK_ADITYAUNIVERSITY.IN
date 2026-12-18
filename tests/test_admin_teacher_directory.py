"""The admin teacher directory uses the authenticated photo route."""
from pathlib import Path

from feedback_system import db, photos
from test_photo_import_no_limit import _admin, _app


def test_teacher_photo_and_initials():
    app = _app()
    client = _admin(app)
    with app.app_context():
        for code, name in [('FAC001', 'Test Faculty'), ('FAC002', 'Example Person')]:
            db.execute("INSERT INTO users(role, username, emp_code, name, password_hash) "
                       "VALUES('teacher',?,?,?,'x')", (code, code, name))
        data = (Path(app.static_folder) / 'img/favicon-emblem.png').read_bytes()
        assert photos.save_photo('FAC001', data, None)[0]
    page = client.get('/admin/teachers').text
    assert 'href="/employee-photo/FAC001"' in page
    assert 'loading="lazy"' in page and 'id="teacher-viewer"' in page
    assert '/employee-photo/FAC002' not in page and '>EP</span>' in page
    assert client.get('/employee-photo/FAC001').mimetype.startswith('image/')
    filtered = client.get('/admin/teachers?q=FAC002').text
    assert 'Example Person' in filtered and 'Test Faculty' not in filtered
