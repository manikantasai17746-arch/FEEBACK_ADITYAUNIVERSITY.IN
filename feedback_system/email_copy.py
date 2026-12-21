"""One-use email copy links. The database never holds the random decryption key."""
import hashlib
import json
import os
import re
import time
from urllib.parse import urlsplit

from cryptography.fernet import Fernet, InvalidToken
from flask import current_app, has_request_context, url_for

from . import db


def email_url(base, endpoint):
    """Flask may already include the configured public mount in the route."""
    path = url_for(endpoint)
    base = base.rstrip('/')
    mount = urlsplit(base).path
    if mount and path.startswith(mount + '/'):
        path = path[len(mount):]
    return base + path


def issue(values, minutes):
    if not has_request_context():
        return None
    # Never build a bearer link from the incoming Host header.
    base = os.environ.get('APP_BASE_URL', '').strip().rstrip('/')
    if not base and os.getenv('VERCEL_PROJECT_PRODUCTION_URL'):
        base = 'https://' + os.environ['VERCEL_PROJECT_PRODUCTION_URL'].rstrip('/')
    if not base and os.getenv('VERCEL_URL'):
        base = 'https://' + os.environ['VERCEL_URL'].rstrip('/')
    if not base:
        return None
    conn = db.get_db()
    # Do not commit a pending SQLite write on behalf of an email caller.
    if getattr(conn, 'in_transaction', False):
        return None
    try:
        url = urlsplit(base)
        if (url.scheme != 'https' or not url.hostname or url.username is not None
                or url.query or url.fragment):
            return None
        key = Fernet.generate_key()
        digest = hashlib.sha256(key).hexdigest()
        encrypted = Fernet(key).encrypt(json.dumps(values).encode()).decode()
        now = int(time.time())
        conn.execute('DELETE FROM email_copy_links WHERE expires_ts<=?', (now,))
        conn.execute('INSERT INTO email_copy_links(key_hash,ciphertext,expires_ts) VALUES(?,?,?)',
                     (digest, encrypted, now + minutes * 60))
        conn.commit()
        kind = 'otp' if 'otp' in values else 'login'
        return email_url(base, 'auth.email_copy') + '#' + kind + '.' + key.decode()
    except Exception:
        conn.rollback()
        current_app.logger.warning('Copy page unavailable. Sending standard email.')
        return None


def redeem(token):
    if not re.fullmatch(r'[A-Za-z0-9_-]{43}=', token):
        return None
    digest = hashlib.sha256(token.encode()).hexdigest()
    row = db.query('SELECT ciphertext,expires_ts FROM email_copy_links WHERE key_hash=?',
                   (digest,), one=True)
    if not row:
        return None
    # Only one concurrent request can consume this entry.
    deleted = db.execute('DELETE FROM email_copy_links WHERE key_hash=?', (digest,))
    if deleted.rowcount != 1 or row['expires_ts'] <= time.time():
        return None
    try:
        data = json.loads(Fernet(token.encode()).decrypt(row['ciphertext'].encode()))
    except InvalidToken:
        return None
    return dict(values=data, remaining=max(0, row['expires_ts'] - int(time.time())))
