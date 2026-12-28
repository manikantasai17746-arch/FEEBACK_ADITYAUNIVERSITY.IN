"""One-time e-mail codes (verify an address / reset a password)."""
import hashlib
import hmac
import os
import secrets
import time

from flask import current_app, session

from . import db, mailer
from .security import reserve_login_attempt

CODE_TTL_SECONDS = 10 * 60
RESEND_COOLDOWN_SECONDS = 60
MAX_ATTEMPTS = 5
STUDENT_LOGIN = 'student_login'
STUDENT_FEEDBACK = 'student_feedback'
STUDENT_COMPLAINT = 'student_complaint'


class Cooldown(Exception):
    def __init__(self, seconds):
        super().__init__(seconds)
        self.seconds = seconds


def _hash(user_id, purpose, code):
    key = str(current_app.config['SECRET_KEY']).encode()
    return hmac.new(key, f'{user_id}:{purpose}:{code}'.encode(), hashlib.sha256).hexdigest()


def student_login_code(email, challenge, code=None):
    """Issue or consume a browser-bound login code under the same roster row lock."""
    return _student_code(email, challenge, code, STUDENT_LOGIN)


def feedback_email_code(user_id, email, challenge, code=None):
    """Bind the feedback proof to the active student, verified address and browser."""
    return _student_code(email, challenge, code, STUDENT_FEEDBACK, expected_uid=user_id)


def _student_code(email, challenge, code, purpose, expected_uid=None):
    conn = db.get_db()
    try:
        lock = ' FOR UPDATE' if db.using_postgres() else ''
        if not lock:
            conn.execute('BEGIN IMMEDIATE')
        roll = email.split('@')[0].upper()
        rows = db.query("SELECT id, name, username, role, roll, email, email_verified, is_active, "
                        "microsoft_provisioned_roll FROM users WHERE role='student' "
                        "AND UPPER(TRIM(roll))=?" + lock, (roll,))
        if len(rows) != 1:
            return None
        student = rows[0]
        uid = student['id']
        if (not student['is_active'] or (student['email'] or '').lower() not in ('', email)
                or student['microsoft_provisioned_roll'] not in (None, student['roll'])
                or db.query('SELECT id FROM users WHERE LOWER(email)=? AND id<>?',
                            (email, uid), one=True)):
            return None
        if expected_uid is not None and (uid != expected_uid or not student['email_verified']
                                            or (student['email'] or '').lower() != email):
            return None
        now = int(time.time())
        row = db.query('SELECT * FROM email_codes WHERE user_id=? AND purpose=? '
                       'ORDER BY id DESC LIMIT 1', (uid, purpose), one=True)
        if code is None:
            if row and now - row['created_ts'] < RESEND_COOLDOWN_SECONDS:
                return None
            digits = f'{secrets.randbelow(1_000_000):06d}'
            digest = _hash(uid, purpose, challenge + ':' + digits)
            conn.execute('DELETE FROM email_codes WHERE user_id=? AND purpose=?', (uid, purpose))
            conn.execute('INSERT INTO email_codes(user_id,purpose,email,code_hash,created_ts,expires_ts) '
                         'VALUES(?,?,?,?,?,?)', (uid, purpose, email, digest, now, now + CODE_TTL_SECONDS))
            conn.commit()
            return digits, digest
        if not row or row['email'] != email or row['expires_ts'] <= now or row['attempts'] >= MAX_ATTEMPTS:
            return None
        digest = _hash(uid, purpose, challenge + ':' + code)
        if not hmac.compare_digest(row['code_hash'], digest):
            conn.execute('UPDATE email_codes SET attempts=attempts+1 WHERE id=?', (row['id'],))
            conn.commit()
            return None
        conn.execute('DELETE FROM email_codes WHERE user_id=? AND purpose=?', (uid, purpose))
        if purpose == STUDENT_LOGIN:
            conn.execute('UPDATE users SET email=?, email_verified=1 WHERE id=?', (email, uid))
        conn.commit()
        return student
    finally:
        # Release the lock on refusals and roll back partial updates on errors.
        conn.rollback()


def send_student_code(user, email, purpose, binding=''):
    if not mailer.student_mail_ok(user['id']):
        return 'Email codes are switched off. Use your authenticator or Microsoft sign-in.'
    if not current_app.testing and not (os.getenv('MAIL_USER', '').strip()
                                        and os.getenv('MAIL_APP_PASSWORD', '').strip()):
        return 'Email delivery is unavailable. Use your authenticator or try again later.'
    uid = user['id']
    limit = 'feedback-email-send' if purpose == STUDENT_FEEDBACK else 'complaint-email-send'
    if not reserve_login_attempt(f'{limit}:{uid}', 5, 900):
        return 'Too many email requests. Try again in 15 minutes.'
    challenge_key = 'feedback_email_challenge' if purpose == STUDENT_FEEDBACK else 'complaint_email_challenge'
    challenge = session.setdefault(challenge_key, secrets.token_urlsafe(24))
    issued = _student_code(email, challenge + binding, None, purpose, expected_uid=uid)
    if not issued:
        return 'A new code could not be issued. Wait at least 60 seconds before resending.'
    digits, digest = issued
    message = mailer.code_email(digits, purpose,
                                CODE_TTL_SECONDS // 60)
    try:
        delivered = mailer.send_email(email, *message)
    except Exception:
        delivered = False
    if not delivered:
        db.execute('DELETE FROM email_codes WHERE user_id=? AND purpose=? AND code_hash=?',
                   (uid, purpose, digest))
        return 'Email delivery failed. Try again or use your authenticator.'
    return None


def check_complaint_code(user_id, email, key, code):
    challenge = session.get('complaint_email_challenge')
    if not challenge or not email:
        return False
    return bool(_student_code(email, challenge + key, code, STUDENT_COMPLAINT, expected_uid=user_id))


def issue(user_id, purpose, email):
    """Create a fresh 6-digit code (replacing older ones) and return it.

    Raises :class:`Cooldown` if a code was issued less than a minute ago.
    """
    now = int(time.time())
    last = db.query('SELECT created_ts FROM email_codes WHERE user_id=? AND purpose=? '
                    'ORDER BY created_ts DESC', (user_id, purpose), one=True)
    if last and now - int(last['created_ts']) < RESEND_COOLDOWN_SECONDS:
        raise Cooldown(RESEND_COOLDOWN_SECONDS - (now - int(last['created_ts'])))
    code = f'{secrets.randbelow(1_000_000):06d}'
    db.execute('DELETE FROM email_codes WHERE user_id=? AND purpose=?', (user_id, purpose))
    db.execute('INSERT INTO email_codes(user_id, purpose, email, code_hash, attempts, '
               'created_ts, expires_ts) VALUES(?,?,?,?,0,?,?)',
               (user_id, purpose, email, _hash(user_id, purpose, code), now,
                now + CODE_TTL_SECONDS))
    return code


def discard(user_id, purpose):
    db.execute('DELETE FROM email_codes WHERE user_id=? AND purpose=?', (user_id, purpose))


def pending(user_id, purpose):
    """The live (unexpired) code row for this user/purpose, or None."""
    row = db.query('SELECT * FROM email_codes WHERE user_id=? AND purpose=?',
                   (user_id, purpose), one=True)
    if row and int(row['expires_ts']) < int(time.time()):
        discard(user_id, purpose)
        return None
    return row


def check(user_id, purpose, code, consume=True):
    """Return the e-mail address the code was sent to if ``code`` is right, else None.

    Wrong guesses are counted; after MAX_ATTEMPTS the code is destroyed.
    A correct code is consumed unless ``consume=False`` (used when two codes must both
    be right before either is spent; the caller then calls :func:`discard`).
    """
    row = pending(user_id, purpose)
    code = (code or '').strip().replace(' ', '')
    if not row:
        return None
    if int(row['attempts']) >= MAX_ATTEMPTS:
        discard(user_id, purpose)
        return None
    if hmac.compare_digest(row['code_hash'], _hash(user_id, purpose, code)):
        if consume:
            discard(user_id, purpose)
        return row['email']
    db.execute('UPDATE email_codes SET attempts=attempts+1 WHERE id=?', (row['id'],))
    if int(row['attempts']) + 1 >= MAX_ATTEMPTS:
        discard(user_id, purpose)
    return None
