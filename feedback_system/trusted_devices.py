"""Trusted devices for the student e-mailed-code sign-in.

A student who ticks "Trust this device" gets a random token in an HttpOnly cookie. Only the
SHA-256 hash of the token is stored, so neither the database nor a log can be used to sign in.
A trusted device skips the e-mailed code for TTL_SECONDS; it never skips anything else (the
authenticator rules for protected forms are unchanged), and a device that is no longer
trusted simply falls back to the e-mailed code or Microsoft sign-in.

Trust ends when: the time runs out, the student removes it (Account security), the account is
deactivated, or the authenticator is reset (admin reset or lost-device recovery).
"""
import hashlib
import secrets
import time

from flask import current_app

from . import db

COOKIE_NAME = 'student_device'
COOKIE_PATH = '/student'
TTL_SECONDS = 30 * 24 * 60 * 60
MAX_DEVICES = 5            # per student; the oldest is dropped when a sixth is added


def _hash(token):
    return hashlib.sha256(str(token).encode('utf-8')).hexdigest()


def issue(user_id):
    """Create a trusted-device record and return the raw token for the cookie."""
    now = int(time.time())
    token = secrets.token_urlsafe(32)
    db.execute('DELETE FROM student_trusted_devices WHERE expires_ts < ?', (now,))
    db.execute('INSERT INTO student_trusted_devices(user_id, token_hash, created_ts, '
               'expires_ts, last_used_ts) VALUES(?,?,?,?,?)',
               (user_id, _hash(token), now, now + TTL_SECONDS, now))
    stale = db.query('SELECT id FROM student_trusted_devices WHERE user_id=? '
                     'ORDER BY created_ts DESC, id DESC', (user_id,))
    for row in stale[MAX_DEVICES:]:
        db.execute('DELETE FROM student_trusted_devices WHERE id=?', (row['id'],))
    return token


def student_for_token(token):
    """The active student this token was issued to, or None (unknown, expired, deactivated)."""
    if not token or len(str(token)) > 200:
        return None
    now = int(time.time())
    row = db.query(
        "SELECT d.id AS device_id, u.* FROM student_trusted_devices d "
        "JOIN users u ON u.id = d.user_id "
        "WHERE d.token_hash=? AND d.expires_ts > ? AND u.role='student' AND u.is_active=1",
        (_hash(token), now), one=True)
    if row:
        db.execute('UPDATE student_trusted_devices SET last_used_ts=? WHERE id=?',
                   (now, row['device_id']))
    return row


def revoke_all(user_id):
    """Forget every trusted device of this student. Returns how many were removed."""
    cur = db.execute('DELETE FROM student_trusted_devices WHERE user_id=?', (user_id,))
    return cur.rowcount or 0


def count(user_id):
    row = db.query('SELECT COUNT(*) AS n FROM student_trusted_devices '
                   'WHERE user_id=? AND expires_ts > ?', (user_id, int(time.time())), one=True)
    return int(row['n']) if row else 0


def set_cookie(response, token):
    response.set_cookie(COOKIE_NAME, token, max_age=TTL_SECONDS, path=COOKIE_PATH,
                        httponly=True, samesite='Lax',
                        secure=bool(current_app.config.get('SESSION_COOKIE_SECURE')))
    return response


def clear_cookie(response):
    response.delete_cookie(COOKIE_NAME, path=COOKIE_PATH)
    return response
