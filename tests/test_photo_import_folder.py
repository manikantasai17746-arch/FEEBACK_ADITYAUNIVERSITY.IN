from io import BytesIO

from PIL import Image

from feedback_system import db
from feedback_system.photos import find_employee, get_photo, has_any_photo, save_photo
from feedback_system.teacher_master import import_teachers
from test_photo_import_no_limit import _admin, _app
from helpers import get_csrf


def _jpg(color=(200, 50, 50)):
    buf = BytesIO()
    Image.new('RGB', (200, 200), color).save(buf, 'JPEG')
    return buf.getvalue()


def _teacher(app, code):
    with app.app_context():
        db.execute("INSERT INTO users(username,name,email,role,emp_code,is_active,password_hash) "
                   "VALUES(?,?,?,?,?,1,'x')", (code, 'T ' + code, code + '@x.edu', 'teacher', code))


def test_folder_photos_match_by_file_name_and_report_each_file():
    app = _app()
    _teacher(app, '12354')
    c = _admin(app)
    html = c.get('/admin/photos/import').get_data(as_text=True)
    assert 'Photos from a folder' in html
    tok = get_csrf(html)
    r = c.post('/admin/photos/import/folder', data={
        '_csrf': tok,
        'photos': [(BytesIO(_jpg()), 'sub/12354.jpg'), (BytesIO(_jpg()), '99999.jpg'),
                   (BytesIO(b'junk'), 'abc.jpg'),
                   (BytesIO(_jpg()), 'bad name!.jpg')]},
        content_type='multipart/form-data')
    res = {x['file']: x['status'] for x in r.get_json()['results']}
    assert res == {'12354.jpg': 'saved', '99999.jpg': 'waiting', 'abc.jpg': 'invalid',
                   'bad name!.jpg': 'invalid'}
    with app.app_context():
        assert has_any_photo('12354')

    def again(extra):
        return c.post('/admin/photos/import/folder', data=dict(
            {'_csrf': tok, 'photos': (BytesIO(_jpg((1, 2, 3))), '12354.jpg')}, **extra),
            content_type='multipart/form-data').get_json()['results'][0]['status']
    assert again({}) == 'skipped'
    assert again({'overwrite': '1'}) == 'replaced'


def test_waiting_photo_connects_when_the_teacher_is_added_from_excel():
    app = _app()
    with app.app_context():
        save_photo('555', _jpg(), None)
        before = get_photo('555')['data']
        picture = ('employee_photos/555.jpg', 'image/jpeg', b'other', 5)
        # A row that carries its own picture must not fail or overwrite by default.
        added, _, _ = import_teachers(
            [(2, '555', 'New Teacher', '', 'new555@x.edu', picture)], None)
        assert added == 1
        assert find_employee('555')['name'] == 'New Teacher'
        assert get_photo('555')['data'] == before
