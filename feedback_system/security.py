"""Security utilities: password hashing, CSRF, RBAC, rate limiting, audit log."""
import functools
import hashlib
import hmac
import logging
import os
import secrets
import threading
import time

from flask import current_app, g, has_request_context, jsonify, redirect, request, session, url_for, abort
from werkzeug.security import check_password_hash, generate_password_hash

from . import db

logger = logging.getLogger(__name__)

# --------------------------------------------------------------------------- #
# Passwords
# --------------------------------------------------------------------------- #
def hash_password(plain):
    # scrypt is memory-hard; fall back to PBKDF2 only if this Python lacks it.
    try:
        return generate_password_hash(plain, method='scrypt')
    except Exception:
        return generate_password_hash(plain, method='pbkdf2:sha256:600000')


_DUMMY_HASH = hash_password('not-a-real-password')


def verify_password(stored_hash, plain):
    if plain is None or len(plain) > 1024:
        return False
    if not stored_hash:
        # Do the same amount of work as a real check so the response time does
        # not reveal whether an account exists.
        try:
            check_password_hash(_DUMMY_HASH, plain)
        except Exception:
            pass
        return False
    try:
        return check_password_hash(stored_hash, plain)
    except Exception:
        return False


# --------------------------------------------------------------------------- #
# Shared default password for students (C1.1)
# --------------------------------------------------------------------------- #
def student_default_passwords():
    """The configured shared default(s) for students, non-empty strings only.

    ``DEFAULT_STUDENT_PASSWORD`` plus ``PREVIOUS_DEFAULT_STUDENT_PASSWORDS`` (a list
    from the environment), so accounts still on an earlier default stay detected
    after the default is changed. Nothing is hard-coded here.
    """
    cfg = current_app.config
    values = [cfg.get('DEFAULT_STUDENT_PASSWORD')]
    values += list(cfg.get('PREVIOUS_DEFAULT_STUDENT_PASSWORDS') or [])
    return [v for v in values if isinstance(v, str) and v]


def is_default_student_hash(password_hash):
    """True if a stored student password hash matches a configured shared default.

    Checked against the hash itself, because ``must_change_password`` is not a
    reliable signal (students are created with the default and the flag at 0).
    The hash is never logged.
    """
    if not password_hash:
        return False
    return any(verify_password(password_hash, candidate)
               for candidate in student_default_passwords())


def is_default_student_password(plain):
    """True if a plaintext candidate equals a configured shared default (constant time)."""
    if not isinstance(plain, str) or not plain:
        return False
    return any(hmac.compare_digest(plain.encode('utf-8'), c.encode('utf-8'))
               for c in student_default_passwords())


def student_college_email(roll):
    """The college address a student must use: ``<roll lower-cased>@<STUDENT_EMAIL_DOMAIN>``.

    None when the domain is not configured (the restriction is then off) or no roll is known.
    """
    domain = (current_app.config.get('STUDENT_EMAIL_DOMAIN') or '').strip().lower().lstrip('@')
    roll = (roll or '').strip().lower()
    if not domain or not roll:
        return None
    return f'{roll}@{domain}'


def is_college_email(email):
    """True if ``email`` is on the college domain (any name before the ``@``).

    When STUDENT_EMAIL_DOMAIN is not configured the restriction is off and any address passes.
    """
    domain = (current_app.config.get('STUDENT_EMAIL_DOMAIN') or '').strip().lower().lstrip('@')
    if not domain:
        return True
    email = (email or '').strip().lower()
    local, sep, host = email.rpartition('@')
    return bool(sep and local and host == domain)


# --------------------------------------------------------------------------- #
# Sessions / current user
# --------------------------------------------------------------------------- #
SESSION_IDLE_SECONDS = 30 * 60        # log out after 30 minutes of inactivity
SESSION_MAX_SECONDS = 8 * 60 * 60     # and always after 8 hours


def login_user(user_row):
    # Reauthentication replaces the old signed session just as logout does.
    logout_user()
    session['uid'] = user_row['id']
    session['role'] = user_row['role']
    session['name'] = user_row['name'] or user_row['username']
    session['token'] = secrets.token_hex(16)      # CSRF token
    now = time.time()
    session['started'] = now
    session['last'] = now
    session.permanent = False


def logout_user():
    if session.get('uid') and session.get('token'):
        now = int(time.time())
        db.execute('DELETE FROM revoked_sessions WHERE expires_ts <= ?', (now,))
        db.execute('INSERT OR IGNORE INTO revoked_sessions(token_hash, expires_ts) VALUES(?,?)',
                   (_db_key(session['token']), now + SESSION_MAX_SECONDS + 1))
    session.clear()


def _session_expired():
    """True when the session is idle too long or older than the maximum age."""
    now = time.time()
    started = session.get('started')
    last = session.get('last')
    if started is None or last is None:       # session created before this change
        session['started'] = session['last'] = now
        return False
    if now - last > SESSION_IDLE_SECONDS or now - started > SESSION_MAX_SECONDS:
        return True
    if now - last > 60:
        session['last'] = now
    return False


def current_user():
    """Return the logged-in user as a dict, cached per request. None if guest."""
    if 'user' in g:
        return g.user
    uid = session.get('uid')
    if uid and _session_expired():
        session.clear()
        uid = None
    user = None
    if uid:
        try:
            row = db.query(
                'SELECT id, role, username, email, name, roll, emp_code, is_active, '
                'must_change_password, email_verified, onboarding_complete, designation, '
                'first_login_complete, microsoft_identity, microsoft_provisioned_roll, '
                'school_code, school_name FROM users WHERE id=?', (uid,), one=True)
        except Exception:
            row = db.query(
                'SELECT id, role, username, email, name, roll, emp_code, is_active, '
                'must_change_password FROM users WHERE id=?', (uid,), one=True)
        if row and row['is_active'] and row['role'] != 'teacher':
            user = dict(row)
            user.setdefault('email_verified', 0)
            user.setdefault('onboarding_complete', 0)
            user.setdefault('designation', None)
            user.setdefault('first_login_complete', 1)
            user.setdefault('school_code', None)
            user.setdefault('school_name', None)
        else:
            session.clear()
    g.user = user
    return user


# --------------------------------------------------------------------------- #
# Decorators
# --------------------------------------------------------------------------- #
def login_required(view):
    @functools.wraps(view)
    def wrapper(*args, **kwargs):
        if not current_user():
            return redirect(url_for('auth.student_login', next=request.path))
        return view(*args, **kwargs)
    return wrapper


def role_required(*roles):
    def decorator(view):
        @functools.wraps(view)
        def wrapper(*args, **kwargs):
            user = current_user()
            if not user:
                # Route the guest to the most relevant login page.
                if 'hod' in roles:
                    target = 'auth.hod_login'
                elif 'dean' in roles:
                    target = 'auth.dean_login'
                elif 'teacher' in roles:
                    target = 'auth.teacher_login'
                elif 'admin' in roles:
                    target = 'auth.admin_login'
                else:
                    target = 'auth.student_login'
                return redirect(url_for(target, next=request.path))
            if user['role'] not in roles:
                abort(403)
            return view(*args, **kwargs)
        return wrapper
    return decorator


# --------------------------------------------------------------------------- #
# Safe redirects
# --------------------------------------------------------------------------- #
def is_safe_next(target):
    """True only for same-site relative paths. Use before redirecting to ?next=."""
    if not target or not isinstance(target, str):
        return False
    if not target.startswith('/') or target.startswith('//') or '\\' in target:
        return False
    return not any(ord(c) < 32 for c in target)


# --------------------------------------------------------------------------- #
# CSRF
# --------------------------------------------------------------------------- #
def csrf_token():
    token = session.get('token')
    if not token:
        token = secrets.token_hex(16)
        session['token'] = token
    return token


def _csrf_ok():
    sent = request.form.get('_csrf') or request.headers.get('X-CSRF-Token')
    expected = session.get('token', '')
    if not sent or not expected:
        return False
    return secrets.compare_digest(sent.encode('utf-8'), expected.encode('utf-8'))


# --------------------------------------------------------------------------- #
# Security headers, cookie flags and CSP nonce
# --------------------------------------------------------------------------- #
def init_security_headers(app):
    """Called from init_csrf(), so no change to the app factory is needed.

    Environment switches (both default off so nothing breaks on first deploy):
      FORCE_HTTPS=1   Secure session cookie + HSTS header. Set once the site is on HTTPS.
      CSP_ENFORCE=1   Enforce the Content-Security-Policy. Until then it only reports
                      problems in the browser console (Report-Only).
    """
    force_https = os.environ.get('FORCE_HTTPS', '0') == '1'
    enforce_csp = os.environ.get('CSP_ENFORCE', '0') == '1'

    app.config['SESSION_COOKIE_HTTPONLY'] = True
    if not app.config.get('SESSION_COOKIE_SAMESITE'):
        app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
    if force_https:
        app.config['SESSION_COOKIE_SECURE'] = True

    @app.before_request
    def _csp_nonce():
        g.csp_nonce = secrets.token_urlsafe(16)

    @app.context_processor
    def _inject_csp_nonce():
        return {'csp_nonce': g.get('csp_nonce', '')}

    @app.after_request
    def _security_headers(resp):
        # A download leaves the page open, so tell the loading screen (loader.js) to hide.
        if resp.headers.get('Content-Disposition', '').startswith('attachment'):
            resp.set_cookie('ffs_download', '1', max_age=60, samesite='Lax',
                            secure=app.config.get('SESSION_COOKIE_SECURE', False))
        nonce = g.get('csp_nonce', '')
        csp = '; '.join([
            "default-src 'self'",
            f"script-src 'self' 'nonce-{nonce}'",
            "style-src 'self' 'unsafe-inline'",
            "img-src 'self' data: blob:",
            "media-src 'self' blob:",
            "font-src 'self' data:",
            "connect-src 'self'",
            "object-src 'none'",
            "base-uri 'self'",
            "form-action 'self'",
            "frame-ancestors 'self'",
        ])
        name = ('Content-Security-Policy' if enforce_csp
                else 'Content-Security-Policy-Report-Only')
        resp.headers[name] = csp
        resp.headers.setdefault('X-Content-Type-Options', 'nosniff')
        resp.headers.setdefault('X-Frame-Options', 'SAMEORIGIN')
        resp.headers.setdefault('Referrer-Policy', 'strict-origin-when-cross-origin')
        resp.headers.setdefault('Permissions-Policy',
                                'camera=(self), microphone=(), geolocation=()')
        resp.headers.setdefault('Cross-Origin-Opener-Policy', 'same-origin')
        resp.headers.setdefault('Cache-Control', 'no-store')
        if force_https:
            resp.headers.setdefault('Strict-Transport-Security',
                                    'max-age=31536000; includeSubDomains')
        return resp


def init_csrf(app):
    @app.before_request
    def _csrf_protect():
        if request.endpoint in ('static', 'favicon') and request.method in ('GET', 'HEAD'):
            return
        if session.get('uid') and session.get('token') and db.query(
                'SELECT 1 FROM revoked_sessions WHERE token_hash=?',
                (_db_key(session['token']),), one=True):
            session.clear()
            g.pop('user', None)
        if request.method in ('POST', 'PUT', 'PATCH', 'DELETE'):
            # Exports/downloads and JSON APIs still must carry the token.
            if not _csrf_ok():
                if request.accept_mimetypes.best == 'application/json' or \
                        request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                    return jsonify(error='CSRF token missing or invalid.'), 400
                abort(400, description='CSRF token missing or invalid.')

    @app.errorhandler(400)
    def _bad_request(err):
        from flask import render_template
        return render_template('error.html', code=400,
                               message=getattr(err, 'description', 'Bad request.'),
                               user=None), 400

    init_security_headers(app)


# --------------------------------------------------------------------------- #
# Simple in-process login rate limiting / lockout
# --------------------------------------------------------------------------- #
_ATTEMPTS = {}
_ATTEMPTS_LOCK = threading.Lock()
_MAX_TRACKED = 5000


def _now():
    return time.time()


def _prune(now):
    """Keep memory bounded: drop the oldest unlocked records when the table is big."""
    if len(_ATTEMPTS) <= _MAX_TRACKED:
        return
    stale = [k for k, r in _ATTEMPTS.items() if r['until'] <= now]
    stale.sort(key=lambda k: _ATTEMPTS[k]['first'])
    for k in stale[:max(1, len(stale) // 2)]:
        _ATTEMPTS.pop(k, None)


def _db_key(key):
    """Hash the key so raw roll numbers / e-mails are never stored and length is bounded."""
    return hashlib.sha256(str(key).encode('utf-8')).hexdigest()


def _mem_locked(key):
    with _ATTEMPTS_LOCK:
        rec = _ATTEMPTS.get(key)
        if not rec:
            return 0
        if rec.get('until', 0) > _now():
            return int(rec['until'] - _now())
        return 0


def _mem_register(key, max_attempts, lock_seconds, window_seconds):
    now = _now()
    with _ATTEMPTS_LOCK:
        _prune(now)
        rec = _ATTEMPTS.get(key)
        if rec is None or (rec['until'] <= now and now - rec['first'] > window_seconds):
            rec = _ATTEMPTS[key] = {'count': 0, 'until': 0, 'first': now}
        rec['count'] += 1
        if rec['count'] >= max_attempts:
            rec['until'] = now + lock_seconds
            rec['count'] = 0
            rec['first'] = now


def login_locked(key):
    """Seconds left on a lockout (0 = not locked). Shared across all server instances.

    Uses the login_attempts table; falls back to in-process memory if the
    database call fails, so a database hiccup can never block every login.
    """
    try:
        row = db.query('SELECT until_ts FROM login_attempts WHERE attempt_key=?',
                       (_db_key(key),), one=True)
        if not row:
            return 0
        left = int(row['until_ts']) - int(_now())
        return left if left > 0 else 0
    except Exception:
        logger.warning('login_attempts lookup failed; using in-memory lockout', exc_info=True)
        return _mem_locked(key)


# Atomic lockout counter (M2).  Every statement below is a single database
# operation, so concurrent requests cannot overwrite each other's increments:
# ``fail_count = fail_count + 1`` is evaluated by the database on the current row
# (SQLite serialises writers; PostgreSQL re-evaluates the UPDATE on the latest row
# after waiting for the row lock).  Only SQL that runs on both databases is used.
_SQL_ENSURE_ROW = ('INSERT INTO login_attempts(attempt_key, fail_count, first_ts, until_ts) '
                   'VALUES(?,0,?,0) ON CONFLICT(attempt_key) DO NOTHING')
_SQL_RESET_EXPIRED = ('UPDATE login_attempts SET fail_count=0, first_ts=?, until_ts=0 '
                      'WHERE attempt_key=? AND until_ts <= ? AND ? - first_ts > ?')
_SQL_INCREMENT = 'UPDATE login_attempts SET fail_count=fail_count+1 WHERE attempt_key=?'
# Reservation variant: counts only while the key is not locked, so attempts refused during
# a lockout are not counted and cannot extend it.
_SQL_INCREMENT_UNLOCKED = ('UPDATE login_attempts SET fail_count=fail_count+1 '
                           'WHERE attempt_key=? AND until_ts <= ?')
_SQL_READ = 'SELECT fail_count, until_ts FROM login_attempts WHERE attempt_key=?'
_SQL_LOCK = ('UPDATE login_attempts SET fail_count=0, first_ts=?, until_ts=? '
             'WHERE attempt_key=? AND fail_count >= ?')


def _count_attempt(key, max_attempts, lock_seconds, window_seconds, respect_lock=False):
    """Count one attempt atomically. Returns (count, until, now), or None.

    ``count`` and ``until`` are read just after this attempt's increment and before
    any lock is applied, so the caller can tell whether the attempt was within the
    limit.  If the count has reached ``max_attempts`` the key is locked for
    ``lock_seconds`` and the count is reset, as before.

    With ``respect_lock`` (reservations) an attempt made while the key is locked is
    not counted at all and None is returned.  Without it (password flows) every
    failure is counted, as it always was.
    """
    now = int(_now())
    k = _db_key(key)
    db.execute(_SQL_ENSURE_ROW, (k, now))
    db.execute(_SQL_RESET_EXPIRED, (now, k, now, now, window_seconds))
    if respect_lock:
        if db.execute(_SQL_INCREMENT_UNLOCKED, (k, now)).rowcount != 1:
            return None                 # locked: refused, and not counted
    else:
        db.execute(_SQL_INCREMENT, (k,))
    row = db.query(_SQL_READ, (k,), one=True)
    count, until = int(row['fail_count']), int(row['until_ts'])
    if count >= max_attempts:
        db.execute(_SQL_LOCK, (now, now + lock_seconds, k, max_attempts))
    if secrets.randbelow(50) == 0:      # occasional cleanup keeps the table small
        db.execute('DELETE FROM login_attempts WHERE until_ts < ? AND first_ts < ?',
                   (now, now - 4 * window_seconds))
    return count, until, now


def register_login_failure(key, max_attempts, lock_seconds, window_seconds=900):
    """Count a failed login (password flows). Behaviour is unchanged from before M2:
    failures older than ``window_seconds`` stop counting, and reaching
    ``max_attempts`` locks the key for ``lock_seconds``. Only the counting is atomic."""
    try:
        _count_attempt(key, max_attempts, lock_seconds, window_seconds)
    except Exception:
        logger.warning('login_attempts write failed; using in-memory lockout', exc_info=True)
        _mem_register(key, max_attempts, lock_seconds, window_seconds)


def reserve_login_attempt(key, max_attempts, lock_seconds, window_seconds=900):
    """Reserve one attempt BEFORE its code is checked. True if it may proceed.

    Used by the OTP path.  Requests that arrive together each reserve an attempt
    first, so no more than ``max_attempts`` attempts are allowed per window, however
    many arrive at once.  An attempt is refused if the key is already locked, or if
    its count is past the limit.  Under heavy concurrency an attempt can be refused
    when it could have been allowed (the count it reads may already include later
    attempts); it is never allowed beyond the limit.
    """
    try:
        result = _count_attempt(key, max_attempts, lock_seconds, window_seconds,
                                respect_lock=True)
        if result is None:
            return False
        count, until, now = result
        return until <= now and count <= max_attempts
    except Exception:
        logger.warning('login_attempts write failed; using in-memory lockout', exc_info=True)
        if _mem_locked(key):
            return False
        _mem_register(key, max_attempts, lock_seconds, window_seconds)
        return True


def clear_login_failures(key):
    try:
        db.execute('DELETE FROM login_attempts WHERE attempt_key=?', (_db_key(key),))
    except Exception:
        logger.warning('login_attempts clear failed', exc_info=True)
    with _ATTEMPTS_LOCK:
        _ATTEMPTS.pop(key, None)


# --------------------------------------------------------------------------- #
# Audit log
# --------------------------------------------------------------------------- #
def insert_audit(conn, action, entity=None, entity_id=None, detail=None, actor=None):
    """Insert on the caller's transaction. The caller owns commit and rollback."""
    if actor is None:
        try:
            actor = current_user()
        except RuntimeError:          # service called outside a request (jobs, tests)
            actor = None
    if detail is not None:
        # One line per entry and bounded size, so logged input cannot forge entries.
        detail = str(detail).replace('\r', ' ').replace('\n', ' ')[:2000]
    conn.execute(
        'INSERT INTO audit_log(actor_user_id, actor_label, action, entity, '
        'entity_id, detail) VALUES(?,?,?,?,?,?)',
        (actor['id'] if actor else None,
         (actor['name'] or actor['username']) if actor else 'system',
         action, entity, entity_id, detail))


def audit(action, entity=None, entity_id=None, detail=None, actor=None):
    try:
        conn = db.get_db()
        insert_audit(conn, action, entity, entity_id, detail, actor)
        conn.commit()
    except Exception:
        # Auditing must never break the request flow, but a failure must not be silent.
        logger.exception('Audit log write failed for action=%s', action)


# --------------------------------------------------------------------------- #
# Department scope helpers (HOD / Dean)
# --------------------------------------------------------------------------- #
def employee_email_in_use(email, uid):
    """Only the same employee's teacher and HOD or Dean profiles can share an address."""
    return db.query(
        """SELECT 1 FROM users other JOIN users owner ON owner.id=?
           WHERE other.id<>owner.id AND LOWER(TRIM(other.email))=?
             AND NOT (((owner.role='teacher' AND other.role IN ('hod','dean'))
                       OR (other.role='teacher' AND owner.role IN ('hod','dean')))
                      AND TRIM(COALESCE(owner.emp_code,''))<>''
                      AND UPPER(TRIM(owner.emp_code))=UPPER(TRIM(COALESCE(other.emp_code,''))))
           LIMIT 1""", (uid, email.strip().lower()), one=True) is not None


def user_branch_ids(user_id):
    """Return the list of branch_id values the user is authorised for."""
    rows = db.query(
        'SELECT branch_id FROM user_department_scopes WHERE user_id=?',
        (user_id,))
    return [r['branch_id'] for r in rows]


def user_has_branch(user_id, branch_id):
    if branch_id is None:
        return False
    row = db.query(
        'SELECT 1 FROM user_department_scopes WHERE user_id=? AND branch_id=?',
        (user_id, branch_id), one=True)
    return bool(row)


def require_branch_access(user, branch_id):
    """Abort 403 when the user has no scope for ``branch_id``.

    Admins always pass. HOD/Dean must have an explicit scope row.
    """
    if not user:
        abort(403)
    if user['role'] == 'admin':
        return True
    if user['role'] not in ('hod', 'dean'):
        abort(403)
    if not user_has_branch(user['id'], branch_id):
        abort(403)
    return True


def scoped_branch_ids_or_none(user):
    """For admin: None (meaning all). For hod/dean: list of branch ids.

    Prefers hod_allocations when present; falls back to user_department_scopes.
    Dean visibility is derived from assigned HODs' allocations.
    """
    if not user:
        return []
    if user['role'] == 'admin':
        return None
    if user['role'] in ('hod', 'dean'):
        # Same answer as the legacy multi-query logic below, but served from the
        # single cached per-request lookup (no extra database trips).
        return [b['id'] for b in scoped_branches(user)]
    if user['role'] == 'hod':
        rows = db.query(
            'SELECT DISTINCT branch_id FROM hod_allocations WHERE hod_user_id=?',
            (user['id'],))
        if rows:
            return [r['branch_id'] for r in rows]
        return user_branch_ids(user['id'])
    if user['role'] == 'dean':
        rows = db.query(
            """SELECT DISTINCT ha.branch_id
               FROM dean_hod_assignments dha
               JOIN hod_allocations ha ON ha.hod_user_id = dha.hod_user_id
               WHERE dha.dean_user_id=?""",
            (user['id'],))
        if rows:
            return [r['branch_id'] for r in rows]
        return user_branch_ids(user['id'])
    return user_branch_ids(user['id'])


def scoped_timetable_ids(user):
    """Timetable ids an HOD has claimed in ``hod_allocations``.

    Returns ``None`` (no timetable restriction) for admins, deans and HODs that
    have no allocation rows (legacy department-scope fallback).  Otherwise a
    list of timetable ids: an HOD who claimed only T1 must see only T1, even
    though the branch scope covers every timetable of that department.
    """
    if not user or user['role'] != 'hod':
        return None
    cache = g.setdefault('_scoped_timetables', {})
    uid = user['id']
    if uid not in cache:
        rows = db.query(
            'SELECT DISTINCT timetable_id FROM hod_allocations WHERE hod_user_id=?',
            (uid,))
        cache[uid] = [r['timetable_id'] for r in rows] or None
    return cache[uid]


def timetable_scope_sql(user, column='t.id'):
    """(sql_fragment, args) restricting ``column`` to the HOD's claimed timetables.

    Empty fragment when no restriction applies.  Fragment starts with ``AND``.
    """
    ids = scoped_timetable_ids(user)
    if ids is None:
        return '', ()
    ph = ','.join('?' * len(ids))
    return f' AND {column} IN ({ph})', tuple(ids)


def scoped_branches(user, all_departments=False):
    """Branch rows (id, code, name) the HOD/Dean may see, in ONE query.

    An HOD or Dean sees their working department unless the overview picker
    requests the full list with ``all_departments=True``.

    Same rules as :func:`scoped_branch_ids_or_none` (allocations first, then the
    explicit department scopes) but it returns the branch rows directly, so a
    portal page no longer needs a separate "which ids" query followed by a
    "load those branches" query.  Admins get every branch.
    """
    if not user:
        return []
    uid = user['id']
    role = user['role']
    cache = g.setdefault('_scoped_branches', {})
    if uid in cache:
        rows = cache[uid]
    else:
        rows = _load_scoped_branches(uid, role)
        cache[uid] = rows
    if role == 'hod' and not all_departments:
        picked = hod_working_department_id(user)
        if picked is not None:
            # Intersect with current permissions, including Dean release restrictions.
            return [b for b in rows if b['id'] == picked]
    if role == 'dean' and not all_departments:
        # The Dean picked one working department on the dashboard: every Dean page
        # (and every scope helper built on this function) now sees only that one.
        picked = _dean_working_department_id(user, rows)
        if picked:
            return [b for b in rows if b['id'] == picked]
    return rows


def hod_working_department_id(user):
    choice = session.get('hod_dept') if has_request_context() else None
    if choice and choice[0] == user['id']:
        return choice[1]
    return None


def select_hod_department(user, raw):
    allowed = scoped_branches(user, all_departments=True)
    selected = pick_department(allowed, raw)
    if selected is not None:
        session['hod_dept'] = [user['id'], selected]
    elif not raw or raw == 'all':
        session.pop('hod_dept', None)


DEAN_DEPT_SESSION_KEY = 'dean_dept'


def _dean_working_department_id(user, scoped_rows):
    """The Dean's saved working department, or None for "all departments".

    The choice lives in the signed session as [dean user id, branch id].  It is
    re-checked against the Dean's own departments on every request, so a stale or
    hand-edited value can never widen (or leave) the Dean's scope.
    """
    raw = session.get(DEAN_DEPT_SESSION_KEY)
    if (not isinstance(raw, (list, tuple)) or len(raw) != 2
            or raw[0] != user['id'] or isinstance(raw[1], bool)):
        return None
    return raw[1] if raw[1] in {b['id'] for b in scoped_rows} else None


def dean_working_department(user):
    """Branch row (id, code, name) of the Dean's working department, else None."""
    if not user or user['role'] != 'dean':
        return None
    everything = scoped_branches(user, all_departments=True)
    picked = _dean_working_department_id(user, everything)
    return next((b for b in everything if b['id'] == picked), None) if picked else None


def set_dean_working_department(user, branch_id):
    """Save the Dean's working department (None = all). Returns the branch id kept."""
    allowed = {b['id'] for b in scoped_branches(user, all_departments=True)}
    if branch_id in allowed:
        session[DEAN_DEPT_SESSION_KEY] = [user['id'], branch_id]
        return branch_id
    session.pop(DEAN_DEPT_SESSION_KEY, None)
    return None


def pick_department(branches, raw):
    """The Department chosen with ``?branch_id=`` (or a JSON ``branch_id``), or None for "all".

    ``branches`` are the HOD's own departments (rows with an ``id``).  The raw value is
    only trusted when it is a plain whole number that matches one of them; anything
    else (empty, non-numeric, another HOD's department) means "All departments", so a
    hand-edited URL or request body can never widen the scope.  Re-run on every request.
    """
    if raw is None or isinstance(raw, bool):
        return None
    try:
        picked = int(str(raw).strip())
    except (TypeError, ValueError):
        return None
    return picked if picked in {b['id'] for b in (branches or [])} else None


def _load_scoped_branches(uid, role):
    if role == 'admin':
        return db.query('SELECT id, code, name FROM branches ORDER BY code')
    if role == 'dean':
        primary = ("SELECT ha.branch_id FROM dean_hod_assignments dha "
                   "JOIN hod_allocations ha ON ha.hod_user_id = dha.hod_user_id "
                   "WHERE dha.dean_user_id=?")
    else:
        primary = "SELECT branch_id FROM hod_allocations WHERE hod_user_id=?"
    # One round trip: use the primary source when it has rows, else the
    # department-scope table.
    rows = db.query(
        f"""SELECT id, code, name FROM department_labels
            WHERE id IN ({primary})
               OR (NOT EXISTS ({primary})
                   AND id IN (SELECT branch_id FROM user_department_scopes
                              WHERE user_id=?))
            ORDER BY code""",
        (uid, uid, uid))
    if role == 'dean' and rows:
        rows = _only_departments_with_active_hod(uid, rows)
    return rows


def _only_departments_with_active_hod(dean_id, rows):
    """For a Dean who has added/removed HODs, keep departments that still have one.

    Removing an HOD must not leave their department in the Dean's picker (or on
    any Dean page) through the Dean's own department scopes.  A Dean who never
    managed HODs keeps every department.
    """
    if not db.query(
            """SELECT 1 AS x FROM dean_hod_assignments WHERE dean_user_id=?
               UNION SELECT 1 FROM dean_hod_exclusions WHERE dean_user_id=? LIMIT 1""",
            (dean_id, dean_id), one=True):
        return rows
    not_excluded = """NOT EXISTS (
        SELECT 1 FROM dean_hod_exclusions e
        JOIN users x ON x.id=e.hod_user_id
        WHERE e.dean_user_id=? AND (e.hod_user_id=u.id OR (
              NULLIF(TRIM(x.emp_code),'') IS NOT NULL
              AND UPPER(TRIM(x.emp_code))=UPPER(TRIM(u.emp_code)))))"""
    assigned = db.query(
        f"""SELECT u.id FROM dean_hod_assignments dha
            JOIN users u ON u.id=dha.hod_user_id AND u.role='hod' AND u.is_active=1
            WHERE dha.dean_user_id=? AND {not_excluded}""", (dean_id, dean_id))
    if assigned:
        hod_ids = [r['id'] for r in assigned]
        ph = ','.join('?' * len(hod_ids))
        have = {r['branch_id'] for r in db.query(
            f"""SELECT branch_id FROM hod_allocations WHERE hod_user_id IN ({ph})
                UNION SELECT branch_id FROM user_department_scopes
                      WHERE user_id IN ({ph})""", tuple(hod_ids) * 2)}
    else:
        # No assigned HOD left: same branch-based fallback the dashboard uses.
        ids = [r['id'] for r in rows]
        ph = ','.join('?' * len(ids))
        have = {r['branch_id'] for r in db.query(
            f"""SELECT ha.branch_id FROM hod_allocations ha
                JOIN users u ON u.id=ha.hod_user_id AND u.role='hod' AND u.is_active=1
                WHERE ha.branch_id IN ({ph}) AND {not_excluded}
                UNION SELECT s.branch_id FROM user_department_scopes s
                JOIN users u ON u.id=s.user_id AND u.role='hod' AND u.is_active=1
                WHERE s.branch_id IN ({ph}) AND {not_excluded}""",
            tuple(ids) + (dean_id,) + tuple(ids) + (dean_id,))}
    return [r for r in rows if r['id'] in have]


def hod_allocation_keys(hod_user_id):
    """Return list of dicts for each exclusive allocation owned by the HOD."""
    return db.query(
        """SELECT ha.id, ha.academic_year_id, ha.branch_id, ha.semester_id,
                  ha.timetable_id, ay.name AS academic_year, b.code AS branch_code,
                  b.name AS branch_name, s.number AS semester_number,
                  s.label AS semester_label, t.code AS timetable_code,
                  t.name AS timetable_name
           FROM hod_allocations ha
           JOIN academic_years ay ON ay.id = ha.academic_year_id
           JOIN branches b ON b.id = ha.branch_id
           JOIN semesters s ON s.id = ha.semester_id
           JOIN timetables t ON t.id = ha.timetable_id
           WHERE ha.hod_user_id=?
           ORDER BY ay.name, b.code, s.number, t.code""",
        (hod_user_id,))


def allocation_owner(academic_year_id, branch_id, semester_id, timetable_id):
    """Return the HOD user_id that owns this exact key, or None."""
    row = db.query(
        """SELECT hod_user_id FROM hod_allocations
           WHERE academic_year_id=? AND branch_id=? AND semester_id=?
             AND timetable_id=?""",
        (academic_year_id, branch_id, semester_id, timetable_id), one=True)
    return row['hod_user_id'] if row else None


def dean_assigned_hod_ids(dean_user_id):
    rows = db.query(
        'SELECT hod_user_id FROM dean_hod_assignments WHERE dean_user_id=?',
        (dean_user_id,))
    return [r['hod_user_id'] for r in rows]
