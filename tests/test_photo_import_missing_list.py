"""After a photo import the page lists employees who still have no photo."""
from io import BytesIO

import openpyxl
from openpyxl.drawing.image import Image as XLImage
from PIL import Image

from feedback_system import db
from helpers import get_csrf
from test_photo_import_no_limit import _admin, _app


def _teacher(app, code, name, active=1):
    with app.app_context():
        db.execute(
            "INSERT INTO users(role, username, emp_code, name, password_hash, is_active) "
            "VALUES('teacher',?,?,?,'x',?)", (code, code, name, active))


def _sheet(code):
    png = BytesIO()
    Image.new('RGB', (200, 200), 'blue').save(png, 'PNG')
    png.seek(0)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(['S.No', 'Time Table', 'Emp.Code', 'Emp.Name', 'Photo'])
    ws.append([1, 'T', code, 'X', None])
    ws.add_image(XLImage(png), 'E2')
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


def test_missing_photo_list_after_import():
    app = _app(limit_bytes=5 * 1024 * 1024)
    _teacher(app, '7001', 'HAS PHOTO')
    _teacher(app, '7002', 'NO PHOTO')
    _teacher(app, '7003', 'LEFT COLLEGE', active=0)
    c = _admin(app)
    tok = get_csrf(c.get('/admin/photos/import').get_data(as_text=True))
    r = c.post('/admin/photos/import', data={
        '_csrf': tok, 'overwrite': '1',
        'workbook': (BytesIO(_sheet('7001')), 'p.xlsx')},
        content_type='multipart/form-data')
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    section = html.split('Teachers still without a photo (1)')[1].split('<h3>')[0]
    assert 'NO PHOTO' in section
    assert 'HAS PHOTO' not in section
    assert 'LEFT COLLEGE' not in section


def test_individual_photo_audits_use_user_id_for_alphanumeric_codes():
    from test_photos_phase1 import _img, _upload
    app = _app()
    _teacher(app, 'CCM11', 'Sample')
    client = _admin(app)
    assert _upload(client, 'CCM11', _img()).status_code == 302
    token = get_csrf(client.get('/photos/manage/CCM11').get_data(as_text=True))
    assert client.post('/admin/photos/CCM11/delete', data={'_csrf': token}).status_code == 302
    with app.app_context():
        uid = db.query("SELECT id FROM users WHERE emp_code='CCM11'", one=True)['id']
        logs = db.query("SELECT action, entity_id FROM audit_log "
                        "WHERE action IN ('photo.upload', 'photo.delete') ORDER BY id")
        assert [(r['action'], r['entity_id']) for r in logs] == [
            ('photo.upload', uid), ('photo.delete', uid)]
