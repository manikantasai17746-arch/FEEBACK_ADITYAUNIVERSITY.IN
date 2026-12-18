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
    manage = client.get('/photos/manage/FAC001?next=/admin/photos').text
    assert 'Skip for now' not in manage
    assert 'Update photo' in manage and 'Save photo' not in manage
    assert 'href="/admin/teachers"' in manage and 'Back to teachers' in manage
    assert 'View in teacher emails' not in manage and 'Remove photo' not in manage
    assert 'name="next" value="/admin/photos"' in manage
    filtered = client.get('/admin/teachers?q=FAC002').text
    assert 'Example Person' in filtered and 'Test Faculty' not in filtered


def test_missing_teacher_details_filters():
    app = _app()
    client = _admin(app)
    with app.app_context():
        image = (Path(app.static_folder) / 'img/favicon-emblem.png').read_bytes()
        for code, email, photo in [('E01', None, True), ('P02', 'staff@college.edu', False),
                                   ('B03', '', False), ('C04', 'valid@college.edu', True),
                                   ('T05', 'staff@example.com', True), ('I06', 'invalid', True)]:
            db.execute("INSERT INTO users(role, username, emp_code, name, password_hash, email) "
                       "VALUES('teacher',?,?,?,'x',?)", (code, code, code, email))
            if photo:
                assert photos.save_photo(code, image, None)[0]
    assert 'Missing email or photo' in client.get('/admin/teachers').text

    def matches(query):
        page = client.get('/admin/teachers?missing=' + query)
        assert page.status_code == 200
        return {code for code in ('E01', 'P02', 'B03', 'C04', 'T05', 'I06')
                if f'Employee code {code}<' in page.text}

    assert matches('any') == {'E01', 'P02', 'B03', 'T05', 'I06'}
    assert matches('email') == {'E01', 'B03', 'T05', 'I06'}
    assert matches('photo') == {'P02', 'B03'}
    assert matches('both') == {'B03'}
    assert matches('photo&q=P02') == {'P02'}
    assert matches('any&branch_id=-1') == set()
    assert client.get('/admin/teachers?missing=unknown').status_code == 400
