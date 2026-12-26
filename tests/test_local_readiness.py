"""Local control checks using only temporary SQLite files."""
import secrets
import sqlite3
from contextlib import closing

from feedback_system import create_app, db, security


def test_production_header_defaults(tmp_path, monkeypatch):
    monkeypatch.setenv('APP_ENV', 'production')
    monkeypatch.setenv('SECRET_KEY', secrets.token_hex(32))
    monkeypatch.delenv('SESSION_COOKIE_SECURE', raising=False)
    monkeypatch.delenv('FORCE_HTTPS', raising=False)
    app = create_app(dict(TESTING=True, AUTO_IMPORT=False, DATABASE_URL=None,
                          DATABASE=str(tmp_path / 'headers.db')))
    response = app.test_client().get('/dean/login', base_url='https://localhost')
    assert response.status_code == 200
    assert app.config['SESSION_COOKIE_SECURE'] and app.config['SESSION_COOKIE_HTTPONLY']
    assert app.config['SESSION_COOKIE_SAMESITE'] == 'Lax'
    assert response.headers['X-Content-Type-Options'] == 'nosniff'
    assert 'max-age=' in response.headers['Strict-Transport-Security']


def test_audit_and_sqlite_restore(tmp_path):
    app = create_app(dict(TESTING=True, AUTO_IMPORT=False, DATABASE_URL=None,
                          SECRET_KEY=secrets.token_hex(32), DATABASE=str(tmp_path / 'source.db')))
    with app.app_context(), closing(sqlite3.connect(tmp_path / 'backup.db')) as backup:
        security.audit('test.snapshot', detail='first\nsecond')
        db.get_db().backup(backup)
    with closing(sqlite3.connect(tmp_path / 'backup.db')) as backup, \
            closing(sqlite3.connect(tmp_path / 'restored.db')) as restored:
        backup.backup(restored)
        assert restored.execute('PRAGMA integrity_check').fetchone() == ('ok',)
        assert not restored.execute('PRAGMA foreign_key_check').fetchall()
        row = restored.execute("SELECT detail FROM audit_log WHERE action='test.snapshot'").fetchone()
        assert row == ('first second',)
