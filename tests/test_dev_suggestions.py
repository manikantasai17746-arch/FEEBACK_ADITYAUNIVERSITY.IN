import io

from PIL import Image

from feedback_system import create_app, db, mailer
from feedback_system.security import hash_password


def test_suggestion_flow(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(mailer, 'send_email', lambda to, *a, **k: sent.append(to) or True)
    monkeypatch.setenv('DEVELOPER_EMAILS', 'dev@example.com')
    monkeypatch.delenv('DEV_PANEL_PASSWORD', raising=False)
    app = create_app({'DATABASE': str(tmp_path / 't.db'), 'DATABASE_URL': None,
                      'AUTO_IMPORT': False, 'TESTING': True})
    with app.app_context():
        uid = db.insert_id(
            "INSERT INTO users(username, name, email, role, password_hash) VALUES(?,?,?,?,?)",
            ('boss', 'Boss', 'boss@example.com', 'admin', hash_password('x' * 12)))
        db.get_db().commit()
    c = app.test_client()
    assert c.get('/dev-desk1774').status_code == 404
    with c.session_transaction() as s:
        s['uid'] = uid
        s['token'] = 'tok'
    page = c.get('/profile')
    assert page.status_code == 200 and b'Suggestion to developers' in page.data
    assert b'id="suggestBot"' in page.data and b'Have a suggestion?' in page.data
    assert page.data.count(b'aria-controls="suggestDialog"') == 1
    assert b'suggestion-card' not in page.data and b'id="suggestOpen"' not in page.data
    assert c.get('/static/img/suggestion-bot.png').mimetype == 'image/png'
    with c.session_transaction() as s:
        token = s['token']
    png = io.BytesIO()
    Image.new('RGB', (40, 40)).save(png, 'PNG')
    png.seek(0)
    r = c.post('/suggestions', data={'_csrf': token, 'message': 'Add export',
                                     'images': (png, 'a.png')})
    assert r.status_code == 302
    assert sent == ['dev@example.com', 'boss@example.com']

    monkeypatch.setenv('DEV_PANEL_PASSWORD', 'long-test-password')
    d = app.test_client()
    assert d.get('/dev-desk1774/image/1').status_code == 404
    assert b'Add export' not in d.get('/dev-desk1774').data
    with d.session_transaction() as s:
        token = s['token']
    d.post('/dev-desk1774', data={'_csrf': token, 'password': 'long-test-password'})
    assert b'Add export' in d.get('/dev-desk1774').data
    assert d.get('/dev-desk1774/image/1').mimetype == 'image/jpeg'
