"""Authentication routes for all three roles."""
import logging
import os
import re
import secrets
import time

from flask import (Blueprint, current_app, flash, jsonify, make_response, redirect,
                   render_template, request, url_for, session)

from . import authenticator, db, mailer, sso, trusted_devices, verification
from .security import (audit, clear_login_failures, current_user, hash_password,
                       is_safe_next, login_locked, login_user, logout_user,
                       register_login_failure, reserve_login_attempt, role_required,
                       verify_password,
                       is_default_student_hash, is_default_student_password,
                       student_college_email, is_college_email)

logger = logging.getLogger(__name__)
bp = Blueprint('auth', __name__)


def _safe_next(default_endpoint):
    nxt = request.args.get('next') or request.form.get('next')
    if is_safe_next(nxt):
        return nxt
    return url_for(default_endpoint)


def _existing_user(ident, role):
    """Resolve an active user for login.

    * admin  — match lowercased username **or** email (bootstrap stores both
      as the admin email).
    * hod/dean — match uppercased emp_code (preferred) or username.
    * student/teacher — match username exactly (historical behaviour).
    """
    if not ident:
        return None
    if role == 'admin':
        key = ident.strip().lower()
        return db.query(
            """SELECT * FROM users
               WHERE role='admin' AND is_active=1
                 AND (LOWER(username) = ?
                      OR LOWER(COALESCE(email, '')) = ?)""",
            (key, key), one=True)
    if role in ('hod', 'dean'):
        key = ident.strip().upper()
        return db.query(
            """SELECT * FROM users
               WHERE role=? AND is_active=1
                 AND (UPPER(COALESCE(emp_code, '')) = ?
                      OR UPPER(username) = ?)""",
            (role, key, key), one=True)
    return db.query(
        'SELECT * FROM users WHERE username=? AND role=? AND is_active=1',
        (ident, role), one=True)


def _login_attempt(role, username, password, redirect_endpoint):
    if role == 'teacher':
        flash('Faculty sign-in is no longer available.', 'error')
        return None
    key = f'{role}:{username}:{request.remote_addr}'
    remaining = login_locked(key)
    if remaining:
        flash(f'Too many failed attempts. Please try again in {remaining} seconds.', 'error')
        return None
    user = _existing_user(username, role)
    if user and verify_password(user['password_hash'], password):
        clear_login_failures(key)
        if role == 'teacher':
            # Force a password change only while the teacher is still on the
            # shared default password; a personal password is left alone.
            still_default = password == current_app.config['DEFAULT_TEACHER_PASSWORD']
            db.execute('UPDATE users SET must_change_password=? WHERE id=?',
                       (1 if still_default else 0, user['id']))
        if role == 'student' and user['must_change_password']:
            # Students are not forced to replace the shared default password (most would
            # forget a new one). An old forced-change flag is cleared at login.
            db.execute('UPDATE users SET must_change_password=0 WHERE id=?', (user['id'],))
        login_user(user)
        return redirect(_safe_next(redirect_endpoint))
    register_login_failure(key, current_app.config['LOGIN_MAX_ATTEMPTS'],
                           current_app.config['LOGIN_LOCKOUT_SECONDS'])
    flash('Invalid credentials. Please check and try again.', 'error')
    return None


# --------------------------------------------------------------------------- #
# First-login account setup (email, then default-password change for teachers)
# --------------------------------------------------------------------------- #
_EMAIL_RE = re.compile(r'^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$')
_SETUP_ENDPOINTS = {'auth.email_copy', 'auth.logout', 'auth.setup_email', 'auth.verify_email',
                    'auth.sso_start', 'auth.sso_callback',
                    # Student Microsoft sign-in (also used to re-confirm identity mid-setup)
                    'auth.student_sso_start', 'auth.student_sso_callback',
                    'auth.change_password', 'static',
                    'hod.onboarding', 'hod.onboarding_verify',
                    'hod.onboarding_save', 'dean.onboarding',
                    'dean.onboarding_verify', 'dean.onboarding_save',
                    'auth.admin_setup_emails', 'auth.admin_setup_emails_verify',
                    # Phase 2: teacher photo step (+ the image it displays)
                    'auth.setup_photo', 'photos.serve', 'teacher_report.download',
                    # Step B: authenticator setup (student, after the e-mail step)
                    'auth.setup_authenticator', 'auth.setup_authenticator_verify',
                    'auth.setup_authenticator_confirm'}


def _home_for(role):
    return {
        'admin': 'admin.dashboard',
        'teacher': 'teacher.dashboard',
        'student': 'student.dashboard',
        'hod': 'hod.dashboard',
        'dean': 'dean.dashboard',
    }.get(role, 'auth.student_login')


# --------------------------------------------------------------------------- #
# One-time first-login order for Teacher / HOD / Dean:
#   1. photo   2. new password   3. confirm e-mail   4. authenticator app
#   5. Teacher Assignment Setup (teachers only; HOD/Dean have no step 5)
# HODs also claim their scope during onboarding. Deans add HODs later via My HODs.
# Step 4 only appears for roles listed in
# AUTHENTICATOR_ENFORCE_ROLES (see authenticator.enforcement_state).
# --------------------------------------------------------------------------- #
_FIRST_LOGIN_ROLES = ('teacher', 'hod', 'dean')


def _setup_on():
    return bool(current_app.config.get('REQUIRE_ACCOUNT_SETUP', True))


def _photo_step_pending(user):
    """The photo step has not been done yet.

    Only teachers have a photo step.  HOD and Dean first login is e-mail, then the new
    password; they add a photo from Profile whenever they like.
    """
    if user.get('role') == 'teacher':
        return not user.get('first_login_complete')
    return False


def _pending_first_login_step(user):
    """First unfinished one-time step before the authenticator.

    Teacher: photo, password, e-mail.  HOD and Dean: verify the official e-mail first, then
    replace the temporary password (nothing else)."""
    role = user.get('role')
    if role not in _FIRST_LOGIN_ROLES:
        return None
    if role in ('hod', 'dean'):
        if not user.get('onboarding_complete'):
            return 'email'
        return 'password' if user.get('must_change_password') else None
    setup_on = _setup_on()
    if setup_on and _photo_step_pending(user):
        return 'photo'
    if user.get('must_change_password'):
        return 'password'
    if role == 'teacher':
        if setup_on and not (user.get('email') or '').strip():
            return 'email'
    elif not user.get('onboarding_complete'):
        return 'email'
    return None


def _step_url(user, step, next_url=None):
    if step == 'photo':
        return url_for('auth.setup_photo')
    if step == 'password':
        return url_for('auth.change_password')
    if user['role'] == 'teacher':
        return url_for('auth.setup_email', next=next_url)
    return url_for('hod.onboarding' if user['role'] == 'hod' else 'dean.onboarding')


def _step_label(user, step):
    """'Step 2 of 5 · One-time setup' for a first-login page, or None."""
    if user.get('role') not in _FIRST_LOGIN_ROLES:
        return None
    steps = ['email', 'password'] if user['role'] in ('hod', 'dean') else ['photo', 'password', 'email']
    state, _until = authenticator.enforcement_state(user['role'], current_app.config)
    if state != 'off':
        steps.append('authenticator')
    if user['role'] == 'teacher':
        steps.append('assignment')
    if step not in steps:
        return None
    return f'Step {steps.index(step) + 1} of {len(steps)} · One-time setup'


def _authenticator_gate(user):
    """Per-role authenticator enforcement. A redirect when the role must enrol now.

    During a role's grace period nothing is blocked: a reminder is shown once per login
    session. See ``authenticator.enforcement_state`` for the configuration.
    """
    # Recovery and verified student replacement require a new authenticator regardless of
    # the normal role enforcement policy.
    if authenticator.needs_reenrollment(user['id']):
        return redirect(url_for('auth.setup_authenticator'))
    state, until = authenticator.enforcement_state(user['role'], current_app.config)
    if state == 'off' or authenticator.is_active(user['id']):
        return None
    if state == 'required':
        return redirect(url_for('auth.setup_authenticator'))
    if request.method == 'GET' and not session.get('auth_grace_shown'):
        session['auth_grace_shown'] = 1
        days = max(0, (until - authenticator.datetime.utcnow().date()).days)
        flash(f'Please set up an authenticator app. It becomes mandatory on {until:%d %b %Y} '
              f'({days} day{"s" if days != 1 else ""} left). Open Security in the menu.', 'warning')
    return None


@bp.route('/email-copy', methods=['GET', 'POST'])
def email_copy():
    """A link grants access only to the values already in that one email."""
    from .email_copy import redeem
    if request.method == 'POST':
        data = redeem(request.form.get('key', ''))
        response = make_response(jsonify(data or {}), 200 if data else 410)
    else:
        response = make_response(render_template('email_copy.html'))
    response.headers['Referrer-Policy'] = 'no-referrer'
    response.headers['Cache-Control'] = 'no-store'
    response.headers['X-Frame-Options'] = 'DENY'
    response.headers['Content-Security-Policy'] = (
        "default-src 'none'; script-src 'self'; connect-src 'self'; style-src 'self'; "
        "base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
    return response


@bp.before_app_request
def _enforce_account_setup():
    if request.endpoint in _SETUP_ENDPOINTS or request.endpoint is None:
        return None
    role = session.get('role')
    # Admin must register + OTP-verify two recovery e-mails (once).
    if (session.get('uid') and role == 'admin'
            and current_app.config.get('REQUIRE_ACCOUNT_SETUP', True)
            and _admin_setup_required(session['uid'])):
        return redirect(url_for('auth.admin_setup_emails'))
    if (session.get('uid') and role == 'admin'
            and current_app.config.get('REQUIRE_ACCOUNT_SETUP', True)):
        # Refused while the Admin recovery procedure is not implemented (always 'off').
        admin = current_user()
        if admin:
            gate = _authenticator_gate(admin)
            if gate:
                return gate
    if not session.get('uid') or role not in ('student', 'teacher', 'hod', 'dean'):
        return None
    user = current_user()
    if not user or user['role'] not in ('student', 'teacher', 'hod', 'dean'):
        return None

    # Teacher: photo -> new password -> confirm e-mail -> authenticator -> Teacher
    # Assignment Setup (photo and e-mail only while account setup is on).
    # HOD / Dean: verify the official e-mail (their onboarding page) -> new password
    # -> authenticator.
    if role in _FIRST_LOGIN_ROLES:
        step = _pending_first_login_step(user)
        if step:
            # Remember that this session is a first login, so the last step can land
            # a teacher on Teacher Assignment Setup.
            session['first_login_flow'] = 1
            return redirect(_step_url(user, step, request.full_path.rstrip('?')
                                      if request.method == 'GET' else None))
        if _setup_on():
            gate = _authenticator_gate(user)
            if gate:
                return gate
        if session.get('first_login_flow') and request.method == 'GET':
            session.pop('first_login_flow', None)
            if role == 'teacher' and request.endpoint != 'teacher.assignment_setup':
                return redirect(url_for('teacher.assignment_setup'))
        return None

    # Student passwords are not changed in the signed-in flow; a stale temporary-password
    # flag must not block their portal or authenticator setup.
    if role != 'student' and user.get('must_change_password'):
        return redirect(url_for('auth.change_password'))

    # Student email setup (existing behaviour, gated by config).
    if current_app.config.get('REQUIRE_ACCOUNT_SETUP', True) and role == 'student':
        if not (user.get('email') or '').strip():
            return redirect(url_for('auth.setup_email', next=request.full_path.rstrip('?')
                                    if request.method == 'GET' else None))

    # Step B: a student must link an authenticator app after the e-mail step
    # (default policy; configurable per role, see authenticator.enforcement_state).
    if role == 'student' and current_app.config.get('REQUIRE_ACCOUNT_SETUP', True):
        gate = _authenticator_gate(user)
        if gate:
            return gate
    return None


def _send_code(user_id, purpose, email):
    """Issue + e-mail a code. Returns (ok, message_if_not_ok)."""
    if purpose in ('verify_email', AUTH_SETUP_PURPOSE):
        who = db.query('SELECT role FROM users WHERE id=?', (user_id,), one=True)
        if who and who['role'] == 'student' and not mailer.student_mail_ok(user_id):
            return False, 'Email codes are switched off. Please continue with Microsoft.'
    try:
        code = verification.issue(user_id, purpose, email)
    except verification.Cooldown as c:
        return False, f'Please wait {c.seconds} seconds before asking for another code.'
    subject, text, html = mailer.code_email(code, purpose, verification.CODE_TTL_SECONDS // 60)
    if not mailer.send_email(email, subject, text, html):
        verification.discard(user_id, purpose)
        return False, ('We could not send the email right now. Please check the address '
                       'and try again, or contact the administrator.')
    return True, None


def _student_email_rule(user):
    """The one address a student may confirm (``<roll>@<college domain>``), or None."""
    if user['role'] != 'student':
        return None
    return student_college_email(user.get('roll') or user.get('username'))


def _grant_enrollment_proofs():
    """Record the student's recent identity proof so the setup key can be shown safely.

    Proof can come from Microsoft/e-mail sign-in or from verifying the current authenticator
    before replacement. Both markers expire after AUTH_SETUP_PROOF_SECONDS.
    """
    until = int(time.time()) + AUTH_SETUP_PROOF_SECONDS
    session['auth_setup_until'] = until
    session['auth_pw_until'] = until


@bp.route('/setup/email', methods=['GET', 'POST'])
@role_required('student', 'teacher')
def setup_email():
    user = current_user()
    if user['role'] == 'teacher':
        # Photo and the new password come before the e-mail step; no skipping ahead.
        step = _pending_first_login_step(user)
        if step in ('photo', 'password'):
            return redirect(_step_url(user, step))
    if (user.get('email') or '').strip() and request.method == 'GET':
        return redirect(url_for(_home_for(user['role'])))
    if request.method == 'POST' and (user.get('email') or '').strip():
        # Step A: a confirmed email is locked. Only an administrator can clear it.
        flash('Your email is already confirmed. Ask an administrator if it must be changed.',
              'error')
    elif request.method == 'POST':
        email = (request.form.get('email') or '').strip().lower()
        college = _student_email_rule(user)
        if not _EMAIL_RE.match(email) or len(email) > 254:
            flash('Please enter a valid email address, e.g. name@gmail.com.'
                  if not college else
                  f'Please enter your college email, e.g. {college}.', 'error')
        elif college and not is_college_email(email):
            domain = college.rpartition('@')[2]
            flash(f'Please enter your college email ending with @{domain}.', 'error')
        else:
            ok, problem = _send_code(user['id'], 'verify_email', email)
            if ok:
                flash(f'We sent a 6-digit code to {email}.', 'success')
                return redirect(url_for('auth.verify_email', next=request.form.get('next') or None))
            flash(problem, 'error')
    return render_template('setup_email.html', sso_providers=sso.providers_for(user['role']),
                           college_email=_student_email_rule(user),
                           step_label=_step_label(user, 'email'))


@bp.route('/setup/email/verify', methods=['GET', 'POST'])
@role_required('student', 'teacher')
def verify_email():
    user = current_user()
    if user['role'] == 'teacher':
        step = _pending_first_login_step(user)
        if step in ('photo', 'password'):
            return redirect(_step_url(user, step))
    row = verification.pending(user['id'], 'verify_email')
    if not row:
        flash('That code has expired. Please enter your email again.', 'warning')
        return redirect(url_for('auth.setup_email'))
    if request.method == 'POST':
        if request.form.get('action') == 'resend':
            ok, problem = _send_code(user['id'], 'verify_email', row['email'])
            flash('A new code has been sent.' if ok else problem, 'success' if ok else 'error')
        else:
            email = verification.check(user['id'], 'verify_email', request.form.get('code'))
            if email:
                # Step A: write only if the email is still empty, so a code sent before
                # the email was confirmed cannot replace it.
                cur = db.execute(
                    "UPDATE users SET email=?, email_verified=1 "
                    "WHERE id=? AND (email IS NULL OR TRIM(email)='')",
                    (email, user['id']))
                if cur.rowcount != 1:
                    flash('Your email is already confirmed. Ask an administrator if it must be changed.',
                          'error')
                    return redirect(url_for('auth.setup_email'))
                audit('user.verify_email', 'users', user['id'], 'Email verified at first login')
                flash('Email confirmed. Thank you!', 'success')
                if user['role'] == 'student':
                    _grant_enrollment_proofs()
                return redirect(_safe_next(_home_for(user['role'])))
            flash('That code is not correct or has expired.', 'error')
            if not verification.pending(user['id'], 'verify_email'):
                return redirect(url_for('auth.setup_email'))
    return render_template('verify_email.html', email=row['email'],
                           step_label=_step_label(user, 'email'))


# --------------------------------------------------------------------------- #
# Authenticator enrollment (all five roles)
#
# Proof required before the secret is shown:
#   * every role: re-enter the current password (rate limited, 15 minutes);
#   * students also: a code e-mailed to the confirmed address (existing step B).
# After the first app code is confirmed, 10 backup codes are rendered ONCE in that same
# response. They are never placed in the session, a redirect or a log.
# --------------------------------------------------------------------------- #
AUTH_SETUP_PURPOSE = 'setup_authenticator'
AUTH_SETUP_PROOF_SECONDS = 15 * 60      # time allowed after each proof is given
ENROLL_ROLES = ('student', 'teacher', 'hod', 'dean', 'admin')


def _setup_proof_valid():
    """The student's e-mailed-code proof."""
    return int(session.get('auth_setup_until') or 0) > int(time.time())


def _pw_proof_valid():
    """The password re-entry proof (every role)."""
    return int(session.get('auth_pw_until') or 0) > int(time.time())


def _enrollment_proofs_ok(user):
    return _pw_proof_valid() and (user['role'] != 'student' or _setup_proof_valid())


def _clear_enrollment_proofs():
    session.pop('auth_setup_until', None)
    session.pop('auth_pw_until', None)


def _on_temporary_password(user):
    """Enrollment is refused while an account is flagged to replace a temporary password
    (staff on the default password or accounts reset by the administrator)."""
    return user['role'] != 'student' and bool(user.get('must_change_password'))


def _no_store(resp):
    resp.headers['Cache-Control'] = 'no-store'
    resp.headers['Pragma'] = 'no-cache'
    return resp


def render_backup_codes(codes, *, reason, user):
    """Render the one-time backup-code page. The codes exist only in this response."""
    continue_url = (url_for('student.dashboard') if user['role'] == 'student' and reason == 'enrolled'
                    else url_for('account_security.index'))
    if reason == 'enrolled' and session.pop('first_login_flow', None) and user['role'] == 'teacher':
        # Last one-time step before Teacher Assignment Setup.
        continue_url = url_for('teacher.assignment_setup')
    resp = make_response(render_template(
        'backup_codes.html', codes=codes, reason=reason,
        # A student who has just finished setup goes straight to My Feedback.
        continue_url=continue_url,
        home_url=url_for(_home_for(user['role']))))
    return _no_store(resp)


QR_LOGO_FILE = 'img/qr-logo.png'        # the emblem shown in the middle of the authenticator QR code


def _qr_logo():
    """(data URI, height/width) of the QR logo, or None if the file is missing."""
    try:
        import base64
        import struct
        path = os.path.join(current_app.static_folder, QR_LOGO_FILE)
        with open(path, 'rb') as fh:
            raw = fh.read()
        img_w, img_h = struct.unpack('>II', raw[16:24])               # PNG header: width, height
        return f"data:image/png;base64,{base64.b64encode(raw).decode('ascii')}", img_h / img_w
    except Exception:
        logger.warning('QR logo could not be loaded; drawing the QR code without it', exc_info=True)
        return None


def _qr_svg(uri):
    """QR code as inline SVG: round dots, rounded eyes and the university emblem in the middle.

    None if it cannot be drawn. The manual setup key is always shown, so a missing library or an
    unexpected rendering error degrades to the key alone instead of breaking the page.
    """
    try:
        from . import qr_art
        return qr_art.styled_svg(uri, logo=_qr_logo(), scale=6)
    except Exception:
        logger.warning('QR code could not be rendered; showing the setup key only',
                       exc_info=True)
        return None


def _notify_authenticator(user, action):
    """Best-effort notice to the registered e-mail. A failure is audited, never raised.

    Students are not e-mailed when they set up their own authenticator app: they have just
    done it themselves, so the notice only adds noise. (Changes and resets still send one.)
    """
    if action == 'added' and user.get('role') == 'student':
        return
    if mailer.mute_for(user.get('role'), user.get('id')):
        return
    try:
        sent = mailer.authenticator_notice(user.get('email'), user.get('name'), action)
    except Exception:
        sent = False
    if not sent:
        audit('user.authenticator_notice_not_sent', 'users', user['id'],
              f'Authenticator notice ({action}) was not sent')


def _grouped(secret):
    return ' '.join(secret[i:i + 4] for i in range(0, len(secret), 4))


def _password_proof_key(user_id):
    return f'authsetup:{user_id}'


@bp.route('/setup/authenticator', methods=['GET', 'POST'])
@role_required(*ENROLL_ROLES)
def setup_authenticator():
    user = current_user()
    role = user['role']
    email = (user.get('email') or '').strip()
    if role == 'student' and not email:
        return redirect(url_for('auth.setup_email'))
    if authenticator.is_active(user['id']):
        return redirect(url_for('account_security.index'))
    step = _pending_first_login_step(user)
    if step == 'photo' or (step == 'email' and role in ('hod', 'dean')):
        return redirect(_step_url(user, step))          # photo (teachers) / e-mail (HOD, Dean) first
    if _on_temporary_password(user):
        flash('Change your temporary password first, then set up the authenticator app.', 'warning')
        return redirect(url_for('auth.change_password'))
    if step:
        # The e-mail step (HOD/Dean: onboarding) comes before the authenticator app.
        return redirect(_step_url(user, step))
    state, until = authenticator.enforcement_state(role, current_app.config)
    ms_ok = (role == 'student' and 'microsoft' in sso.providers_for('student')
             and bool(_student_email_rule(user)) and is_college_email(email))
    ctx = dict(role=role, email=email, microsoft_ok=ms_ok,
               mandatory=(state == 'required' or authenticator.needs_reenrollment(user['id'])),
               home_url=url_for(_home_for(role)),
               step_label=(_step_label(user, 'authenticator')
                           if session.get('first_login_flow') else None))

    if role == 'student' and not (_pw_proof_valid() and _setup_proof_valid()):
        # Students have no password: confirm who they are by signing in with Microsoft again.
        return redirect(url_for('auth.student_sso_start', reauth=1,
                                next=url_for('auth.setup_authenticator')))

    action = request.form.get('action') if request.method == 'POST' else None
    if action == 'password':
        # Password re-entry. Wrong attempts share the OTP limits; the password is never echoed.
        key = _password_proof_key(user['id'])
        remaining = login_locked(key)
        if remaining:
            flash(f'Too many incorrect attempts. Try again in {max(1, remaining // 60)} minutes.',
                  'error')
        else:
            row = db.query('SELECT password_hash FROM users WHERE id=?', (user['id'],), one=True)
            if verify_password(row['password_hash'], request.form.get('password') or ''):
                clear_login_failures(key)
                session['auth_pw_until'] = int(time.time()) + AUTH_SETUP_PROOF_SECONDS
                return redirect(url_for('auth.setup_authenticator'))
            register_login_failure(key, int(current_app.config.get('OTP_MAX_ATTEMPTS', 5)),
                                   int(current_app.config.get('OTP_LOCKOUT_SECONDS', 900)))
            flash('That password is not correct.', 'error')
    if not _pw_proof_valid():
        return render_template('setup_authenticator.html', stage='password', **ctx)

    if role == 'student':
        if action == 'send':
            ok, problem = _send_code(user['id'], AUTH_SETUP_PURPOSE, email)
            if ok:
                flash(f'We sent a 6-digit code to {email}.', 'success')
                return redirect(url_for('auth.setup_authenticator_verify'))
            flash(problem, 'error')
        if not _setup_proof_valid():
            return render_template('setup_authenticator.html', stage='send', **ctx)

    try:
        secret = authenticator.pending_secret(user['id']) or authenticator.begin_enrollment(user['id'])
    except authenticator.AuthenticatorConfigError:
        flash('Authenticator setup is not available yet. Please contact the administrator.', 'error')
        return render_template('setup_authenticator.html', stage='unavailable', **ctx)
    uri = authenticator.provisioning_uri(secret, account=user['username'])
    return render_template('setup_authenticator.html', stage='scan', uri=uri, qr=_qr_svg(uri),
                           secret_display=_grouped(secret), **ctx)


@bp.route('/setup/authenticator/verify', methods=['GET', 'POST'])
@role_required('student')
def setup_authenticator_verify():
    user = current_user()
    email = (user.get('email') or '').strip()
    if not _pw_proof_valid():
        return redirect(url_for('auth.setup_authenticator'))
    row = verification.pending(user['id'], AUTH_SETUP_PURPOSE)
    if not email or not row:
        flash('That code has expired. Please ask for a new one.', 'warning')
        return redirect(url_for('auth.setup_authenticator'))
    if request.method == 'POST':
        if request.form.get('action') == 'resend':
            ok, problem = _send_code(user['id'], AUTH_SETUP_PURPOSE, email)
            flash('A new code has been sent.' if ok else problem, 'success' if ok else 'error')
        else:
            confirmed = verification.check(user['id'], AUTH_SETUP_PURPOSE, request.form.get('code'))
            if confirmed:
                # Proof of e-mail control for a short time only. Stored in the signed session;
                # the TOTP secret itself never goes in the session.
                session['auth_setup_until'] = int(time.time()) + AUTH_SETUP_PROOF_SECONDS
                return redirect(url_for('auth.setup_authenticator'))
            flash('That code is not correct or has expired.', 'error')
            if not verification.pending(user['id'], AUTH_SETUP_PURPOSE):
                return redirect(url_for('auth.setup_authenticator'))
    return render_template('setup_authenticator_verify.html', email=email)


@bp.route('/setup/authenticator/confirm', methods=['POST'])
@role_required(*ENROLL_ROLES)
def setup_authenticator_confirm():
    user = current_user()
    if not _enrollment_proofs_ok(user) or _on_temporary_password(user):
        flash('Please confirm your identity again to continue the authenticator setup.', 'error')
        return redirect(url_for('auth.setup_authenticator'))
    code = (request.form.get('code') or '').strip()
    try:
        ok = authenticator.confirm_enrollment(user['id'], code)
    except authenticator.AuthenticatorConfigError:
        flash('Authenticator setup is not available yet. Please contact the administrator.', 'error')
        return redirect(url_for('auth.setup_authenticator'))
    if ok:
        _clear_enrollment_proofs()
        # Setting up the app does NOT count as giving the feedback code: "Give feedback" asks
        # for a fresh code from the app (student.verify_code), even right after setup.
        audit('user.authenticator_enrolled', 'users', user['id'], 'Authenticator app set up')
        _notify_authenticator(user, 'added')
        if user['role'] == 'student':
            # Students recover with an e-mailed code, so there are no codes to save.
            flash('Your authenticator app is set up.', 'success')
            return redirect(url_for('student.dashboard'))
        try:
            codes = authenticator.regenerate_backup_codes(user['id'])
        except Exception:
            logger.warning('Backup codes could not be created after enrollment', exc_info=True)
            flash('Your authenticator app is set up, but the backup codes could not be created. '
                  'Create them from the Security page.', 'warning')
            return redirect(url_for('account_security.index'))
        audit('user.backup_codes_generated', 'users', user['id'], 'Backup codes created at setup')
        return render_backup_codes(codes, reason='enrolled', user=user)
    locked = authenticator.otp_locked_seconds(user['id'])
    if locked:
        flash(f'Too many incorrect codes. Try again in {max(1, locked // 60)} minutes.', 'error')
    else:
        flash('That code is not correct. Check the app and try again.', 'error')
    return redirect(url_for('auth.setup_authenticator'))


@bp.route('/setup/authenticator/reset', methods=['POST'])
@role_required('student')
def reset_student_authenticator():
    """Direct reset while student e-mails are off: no code and no e-mail.

    The old authenticator and backup codes are removed at once.  No enrollment proof is
    granted, so ``setup_authenticator`` sends the student through a fresh Microsoft
    sign-in before a new setup key is shown.
    """
    user = current_user()
    uid = user['id']
    if mailer.student_mail_ok(uid):
        flash('Use the code from your current authenticator app, or the e-mailed recovery '
              'code, to change it.', 'warning')
        return redirect(url_for('account_security.index'))
    if not authenticator.is_active(uid):
        flash('There is no active authenticator to reset. Set one up first.', 'warning')
        return redirect(url_for('auth.setup_authenticator'))
    if not reserve_login_attempt(f'student-auth-reset:{uid}', 5, 900):
        flash('Too many reset attempts. Try again in 15 minutes.', 'error')
        return redirect(url_for('account_security.index'))
    try:
        replaced = authenticator.replace_active_authenticator(uid)
    except authenticator.AuthenticatorConfigError:
        flash('The authenticator cannot be reset right now. Please contact the administrator.',
              'error')
        return redirect(url_for('account_security.index'))
    if not replaced:
        flash('Your authenticator changed in another request. Refresh Security and try again.',
              'warning')
        return redirect(url_for('account_security.index'))
    for key in ('auth_setup_until', 'auth_pw_until', 'feedback_code_ok'):
        session.pop(key, None)
    audit('user.authenticator_reset_direct', 'users', uid,
          'Student reset the authenticator without a code (e-mail codes are off); '
          'Microsoft re-sign-in required for the new setup')
    _notify_authenticator(user, 'replaced')
    flash('Your old authenticator and backup codes were removed. Sign in with Microsoft '
          'again to set up your new authenticator.', 'success')
    return redirect(url_for('auth.setup_authenticator'))


@bp.route('/setup/authenticator/replace', methods=['POST'])
@role_required('student')
def replace_student_authenticator():
    user = current_user()
    uid = user['id']
    if not authenticator.is_active(uid):
        flash('There is no active authenticator to change. Set one up first.', 'warning')
        return redirect(url_for('auth.setup_authenticator'))

    code = (request.form.get('code') or '').strip()
    if not authenticator.CODE_RE.fullmatch(code):
        flash('Enter the current 6-digit code from your authenticator app.', 'error')
        return redirect(url_for('account_security.index'))
    try:
        ok, reason = authenticator.verify_second_factor(uid, code)
    except authenticator.AuthenticatorConfigError:
        flash('The authenticator cannot be checked right now. Please contact the administrator.',
              'error')
        return redirect(url_for('account_security.index'))
    if reason == 'locked':
        flash(f'Too many incorrect codes. Try again in '
              f'{max(1, authenticator.otp_locked_seconds(uid) // 60)} minutes.', 'error')
        return redirect(url_for('account_security.index'))
    if not ok or reason != 'totp':
        flash('That code is not correct. Wait for the next code in the app and try again.',
              'error')
        return redirect(url_for('account_security.index'))

    try:
        replaced = authenticator.replace_active_authenticator(uid)
    except authenticator.AuthenticatorConfigError:
        flash('The authenticator cannot be changed right now. Please contact the administrator.',
              'error')
        return redirect(url_for('account_security.index'))
    if not replaced:
        flash('Your authenticator changed in another request. Refresh Security and try again.',
              'warning')
        return redirect(url_for('account_security.index'))

    _grant_enrollment_proofs()
    session.pop('feedback_code_ok', None)
    audit('user.authenticator_replaced', 'users', uid,
          'Student replaced authenticator after verifying its current code')
    _notify_authenticator(user, 'replaced')
    flash('Your old authenticator and backup codes were removed. Set up your new authenticator now.',
          'success')
    return redirect(url_for('auth.setup_authenticator'))


# --------------------------------------------------------------------------- #
# Google / Microsoft sign-in: verifies the e-mail without sending a code
# --------------------------------------------------------------------------- #
def _sso_redirect_uri(provider):
    return url_for('auth.sso_callback', provider=provider, _external=True)


def _store_sso_email(user, email, provider):
    """Save a provider-verified e-mail on the user. Returns an error message or None."""
    current = (user.get('email') or '').strip().lower()
    if current and current != email:
        return ('This account already has a different email on file. '
                'Ask the administrator to update it.')
    from .security import employee_email_in_use
    taken = employee_email_in_use(email, user['id'])
    if taken:
        return ('That email address is already linked to another account. '
                'Please contact the administrator.')
    db.execute('UPDATE users SET email=?, email_verified=1 WHERE id=?', (email, user['id']))
    verification.discard(user['id'], 'verify_email')
    audit('user.verify_email', 'users', user['id'], f'Email verified via {provider} sign-in')
    return None


@bp.route('/sso/<provider>/start')
@role_required('student', 'teacher')
def sso_start(provider):
    user = current_user()
    if (provider not in sso.PROVIDERS or not sso.enabled(provider)
            or provider not in sso.providers_for(user['role'])):
        flash('That sign-in option is not available. You can use the email code instead.', 'error')
        return redirect(url_for('auth.setup_email'))
    state = secrets.token_urlsafe(24)
    nonce = secrets.token_urlsafe(24)
    session['sso'] = {'provider': provider, 'state': state, 'nonce': nonce,
                      'uid': user['id'], 'expires': time.time() + 600}
    return redirect(sso.authorize_url(provider, _sso_redirect_uri(provider), state, nonce))


@bp.route('/sso/<provider>/callback')
@role_required('student', 'teacher')
def sso_callback(provider):
    pending = session.pop('sso', None) or {}
    user = current_user()
    if (provider not in sso.PROVIDERS or pending.get('provider') != provider
            or pending.get('expires', 0) <= time.time() or pending.get('uid') != user['id']
            or not sso.matches_state(pending.get('state'), request.args.get('state'))):
        flash('That sign-in link has expired. Please try again.', 'error')
        return redirect(url_for('auth.setup_email'))
    if request.args.get('error'):
        flash('Sign-in was cancelled. You can try again or use the email code.', 'warning')
        return redirect(url_for('auth.setup_email'))
    code = request.args.get('code') or ''
    if not code:
        flash('Sign-in did not complete. Please try again.', 'error')
        return redirect(url_for('auth.setup_email'))
    try:
        claims = sso.fetch_claims(provider, code, _sso_redirect_uri(provider))
        if user['role'] == 'student':
            sso.verified_student_identity(claims, pending['nonce'])
            if provider != sso.MICROSOFT or not sso.student_matches(user, claims):
                raise sso.SSOError('Use the Microsoft account linked to your student record.')
            _grant_enrollment_proofs()
            return redirect(url_for('student.dashboard'))
        email = sso.verified_email(provider, claims, pending['nonce'],
                                   sso.client_credentials(provider)[0])
    except sso.SSOError as exc:
        flash(str(exc), 'error')
        return redirect(url_for('auth.setup_email'))
    problem = _store_sso_email(user, email, provider)
    if problem:
        flash(problem, 'error')
        return redirect(url_for('auth.setup_email'))
    flash(f'Email confirmed with {provider.title()}: {email}', 'success')
    return redirect(url_for(_home_for(user['role'])))


# --------------------------------------------------------------------------- #
# First-login photo step (Teacher / HOD / Dean) - the FIRST one-time step
# --------------------------------------------------------------------------- #
@bp.route('/setup/photo', methods=['GET', 'POST'])
@role_required('teacher', 'hod', 'dean')
def setup_photo():
    """First onboarding step: show the photo the admin loaded for this person.

    Faculty do not choose their own photo: the college supplies it and the admin
    uploads it (Admin -> Photos). This step only shows what is on file (or the
    initials avatar) and lets the person continue.
    """
    from . import photos
    user = current_user()
    if not _photo_step_pending(user):
        return redirect(url_for(_home_for(user['role'])))
    code = photos.normalize_emp(user.get('emp_code'))
    if request.method == 'POST':
        if (request.form.get('action') or 'continue') == 'upload' or request.files.get('photo'):
            flash('Photos are added by the administrator. You cannot upload one yourself.',
                  'warning')
        else:
            return _finish_first_login(user, skipped=not (code and photos.has_any_photo(code)))
    return render_template(
        'setup_photo.html', emp_code=code, designation=user.get('designation'),
        has_photo=bool(code and photos.has_any_photo(code)),
        step_label=_step_label(user, 'photo'))


def _finish_first_login(user, skipped):
    """The photo step is done; the gate sends the person to the next pending step."""
    db.execute('UPDATE users SET first_login_complete=1 WHERE id=?', (user['id'],))
    audit(f"{user['role']}.first_login_complete", 'users', user['id'],
          'Photo step skipped' if skipped else 'Photo step done')
    session['first_login_flow'] = 1
    flash('Photo confirmed. Please continue with the next setup step.', 'success')
    return redirect(url_for(_home_for(user['role'])))


# --------------------------------------------------------------------------- #
# Admin: two OTP-verified recovery e-mails + two-e-mail forgot-password
# --------------------------------------------------------------------------- #
def _mail_can_work():
    """Do not lock the admin out when the server has no mail account at all."""
    return mailer.is_configured() or not os.environ.get('VERCEL')


def _admin_setup_required(uid):
    if not _mail_can_work():
        return False
    row = db.query('SELECT recovery_email1, recovery_email2 FROM users WHERE id=?',
                   (uid,), one=True)
    return not (row and (row['recovery_email1'] or '').strip()
                and (row['recovery_email2'] or '').strip())


def _admin_pairs(user):
    u = dict(user)
    return [e for e in ((u.get('recovery_email1') or '').strip().lower(),
                        (u.get('recovery_email2') or '').strip().lower()) if e]


@bp.route('/admin/setup-emails', methods=['GET', 'POST'])
@role_required('admin')
def admin_setup_emails():
    """Step 1: the admin enters two different e-mails; a code goes to each."""
    user = current_user()
    if request.method == 'POST':
        e1 = (request.form.get('email1') or '').strip().lower()
        e2 = (request.form.get('email2') or '').strip().lower()
        confirm1 = (request.form.get('confirm1') or '').strip().lower()
        confirm2 = (request.form.get('confirm2') or '').strip().lower()
        if not all(_EMAIL_RE.match(e) and len(e) <= 254 for e in (e1, e2)):
            flash('Please enter two valid email addresses.', 'error')
        elif e1 == e2:
            flash('The two email addresses must be different.', 'error')
        elif e1 != confirm1 or e2 != confirm2:
            flash('Each email must match its confirmation box.', 'error')
        else:
            ok1, p1 = _send_code(user['id'], 'admin_email_1', e1)
            ok2, p2 = _send_code(user['id'], 'admin_email_2', e2)
            if ok1 and ok2:
                session['adm_setup'] = {'e1': e1, 'e2': e2, 'ok1': False, 'ok2': False}
                flash('We sent a 6-digit code to each email address.', 'success')
                return redirect(url_for('auth.admin_setup_emails_verify'))
            flash(p1 or p2, 'error')
    current = _admin_pairs(user)
    return render_template('admin_setup_emails.html', current=current)


@bp.route('/admin/setup-emails/verify', methods=['GET', 'POST'])
@role_required('admin')
def admin_setup_emails_verify():
    """Step 2: enter the code received on EACH address."""
    user = current_user()
    st = session.get('adm_setup')
    if not st:
        return redirect(url_for('auth.admin_setup_emails'))
    if request.method == 'POST':
        action = request.form.get('action') or ''
        if action in ('resend1', 'resend2'):
            i = action[-1]
            ok, problem = _send_code(user['id'], f'admin_email_{i}', st['e' + i])
            flash('A new code has been sent.' if ok else problem, 'success' if ok else 'error')
        else:
            for i in ('1', '2'):
                if st['ok' + i]:
                    continue
                code = (request.form.get('code' + i) or '').strip()
                if not code:
                    continue
                if verification.check(user['id'], f'admin_email_{i}', code):
                    st['ok' + i] = True
                else:
                    flash(f'The code for email {i} is not correct or has expired.', 'error')
            session['adm_setup'] = st
            if st['ok1'] and st['ok2']:
                db.execute('UPDATE users SET recovery_email1=?, recovery_email2=? WHERE id=?',
                           (st['e1'], st['e2'], user['id']))
                audit('admin.recovery_emails', 'users', user['id'],
                      'Admin verified two recovery emails')
                session.pop('adm_setup', None)
                flash('Both email addresses are verified. Password recovery is now enabled.',
                      'success')
                return redirect(url_for('admin.dashboard'))
    return render_template('admin_setup_emails_verify.html', st=st)


@bp.route('/admin/forgot-password', methods=['GET', 'POST'])
def admin_forgot_password():
    """Admin gives BOTH registered e-mails; a code goes to one of them (random)."""
    if request.method == 'POST':
        key = f'adminreset:{request.remote_addr}'
        remaining = login_locked(key)
        if remaining:
            flash(f'Too many attempts. Please try again in {remaining} seconds.', 'error')
            return render_template('admin_forgot_password.html')
        e1 = (request.form.get('email1') or '').strip().lower()
        e2 = (request.form.get('email2') or '').strip().lower()
        if not (_EMAIL_RE.match(e1) and _EMAIL_RE.match(e2)) or e1 == e2:
            flash('Enter your two different registered email addresses.', 'error')
            return render_template('admin_forgot_password.html')
        target_user = None
        for u in db.query("SELECT * FROM users WHERE role='admin' AND is_active=1"):
            if set(_admin_pairs(u)) == {e1, e2} and len(_admin_pairs(u)) == 2:
                target_user = u
                break
        if target_user:
            send_to = secrets.choice(_admin_pairs(target_user))   # either one, at random
            ok, problem = _send_code(target_user['id'], 'reset_password', send_to)
            if not ok and 'wait' in problem:
                flash(problem, 'error')
                return render_template('admin_forgot_password.html')
            clear_login_failures(key)
            session['reset_who'] = ['admin', target_user['username']]
        else:
            register_login_failure(key, current_app.config['LOGIN_MAX_ATTEMPTS'],
                                   current_app.config['LOGIN_LOCKOUT_SECONDS'])
            session['reset_who'] = ['admin', e1]
        # Same answer whether or not the two emails matched (no probing).
        flash('If both emails match the registered ones, a 6-digit code has been sent to '
              'one of them. Check both inboxes.', 'info')
        return redirect(url_for('auth.reset_password'))
    return render_template('admin_forgot_password.html')


# --------------------------------------------------------------------------- #
# Forgot password (code sent to the verified e-mail on file)
# --------------------------------------------------------------------------- #
_RESET_ROLES = {'student': 'Roll number',
                'hod': 'Employee code', 'dean': 'Employee code'}
_RESET_LOGIN = {'admin': 'auth.admin_login', 'teacher': 'auth.teacher_login',
                'hod': 'auth.hod_login', 'dean': 'auth.dean_login'}
_RESET_INFO = ('Enter the 6-digit code from your authenticator app (or one of your backup codes). '
               'If you have not set up an authenticator app yet, a 6-digit code was emailed to '
               'your confirmed email instead.')
# HOD and Dean always reset by e-mailed OTP, even with an authenticator set up.
_EMAIL_OTP_ROLES = ('hod', 'dean')
_EMAIL_OTP_INFO = ('If the account exists and has an email on file, a 6-digit OTP has been sent '
                   'to it. It is valid for 10 minutes.')


def _resets_with_app(user, role):
    """True when this password reset is proved with the authenticator, not an e-mail."""
    return (role not in ('admin',) + _EMAIL_OTP_ROLES
            and authenticator.is_active(user['id']))


def _send_reset_code(user_id, role, email):
    """``_send_code`` for a reset. HOD/Dean requests are also capped per hour, because the
    e-mailed OTP is their only proof here and each new code allows five more guesses."""
    if role in _EMAIL_OTP_ROLES and not reserve_login_attempt(
            f'resetmail:{user_id}', 5, 3600, window_seconds=3600):
        return False, 'Too many OTP requests. Please wait an hour and try again.'
    return _send_code(user_id, 'reset_password', email)


def _reset_user(ident, role):
    """The account a reset is for. HOD and Dean are found by the e-mail on their account,
    only within that role. An e-mail shared by two accounts of the role matches neither."""
    if role not in _EMAIL_OTP_ROLES:
        return _existing_user(ident, role)
    rows = db.query('SELECT * FROM users WHERE role=? AND is_active=1 '
                    "AND LOWER(TRIM(COALESCE(email, '')))=?", (role, ident))
    return rows[0] if ident and len(rows) == 1 else None


def _normalise_ident(role, ident):
    ident = (ident or '').strip()
    return ident.lower() if role in ('admin',) + _EMAIL_OTP_ROLES else ident.upper() if role == 'student' else ident


@bp.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():
    if request.method == 'POST':
        role = request.form.get('role') or 'student'
        if role == 'admin':
            return redirect(url_for('auth.admin_forgot_password'))
        ident = _normalise_ident(role, request.form.get('ident'))
        if role not in _RESET_ROLES or not ident:
            flash('Please enter your email ID.' if role in _EMAIL_OTP_ROLES
                  else 'Please enter your ID.', 'error')
        else:
            user = _reset_user(ident, role)
            email = ((user['email'] if user else '') or '').strip()
            # A user with an active authenticator proves themselves with an app code or a
            # backup code, so no email is sent (saves mail cost). Everyone else keeps the
            # emailed-code reset. The browser is told the same thing either way.
            if user and email and not _resets_with_app(user, role):
                ok, problem = _send_reset_code(user['id'], role, email)
                if not ok and 'wait' in problem:
                    flash(problem, 'error')
                    return render_template('forgot_password.html', roles=_RESET_ROLES,
                                           role=role, ident=ident)
            session['reset_who'] = [role, ident]
            # Same answer whether or not the account exists (no user enumeration).
            flash(_EMAIL_OTP_INFO if role in _EMAIL_OTP_ROLES else _RESET_INFO, 'info')
            return redirect(url_for('auth.reset_password'))
    if request.args.get('role') == 'admin':
        return redirect(url_for('auth.admin_forgot_password'))
    return render_template('forgot_password.html', roles=_RESET_ROLES,
                           role=request.args.get('role', 'student'), ident='')


def _check_reset_code(user, role, code):
    """Check the code for a forgotten-password reset. Returns 'totp', 'backup', 'email' or None.

    An account with an active authenticator is checked against an app code or an unused
    backup code (rate limited, never removes the authenticator). Any other account uses the
    emailed code. The admin keeps the emailed-code flow (separate two-email recovery).
    """
    if not user:
        return None
    if _resets_with_app(user, role):
        try:
            ok, reason = authenticator.verify_recovery_code(user['id'], code)
        except authenticator.AuthenticatorConfigError:
            logger.error('Authenticator secret could not be decrypted for user %s', user['id'])
            return None
        return reason if ok else None
    return 'email' if verification.check(user['id'], 'reset_password', code) else None


@bp.route('/forgot-password/reset', methods=['GET', 'POST'])
def reset_password():
    who = session.get('reset_who')
    if not who:
        return redirect(url_for('auth.forgot_password'))
    role, ident = who
    user = _reset_user(ident, role)
    if request.method == 'POST':
        if request.form.get('action') == 'resend':
            if role == 'admin':
                pair = _admin_pairs(user) if user else []
                email = secrets.choice(pair) if len(pair) == 2 else ''
            else:
                email = ((user['email'] if user else '') or '').strip()
            if user and email and not _resets_with_app(user, role):
                ok, problem = _send_reset_code(user['id'], role, email)
                flash('A new code has been sent.' if ok else problem, 'success' if ok else 'error')
            else:
                flash('If your account uses an emailed code, a new one has been sent. '
                      'Authenticator codes come from your app.', 'info')
        else:
            new = request.form.get('new_password') or ''
            confirm = request.form.get('confirm_password') or ''
            if len(new) < 8:
                flash('New password must be at least 8 characters.', 'error')
            elif new != confirm:
                flash('The new passwords do not match.', 'error')
            elif role == 'teacher' and new == current_app.config['DEFAULT_TEACHER_PASSWORD']:
                flash('Please choose a new password — not the default one.', 'error')
            elif role == 'student' and is_default_student_password(new):
                flash('Please choose a new password — not the default one.', 'error')
            else:
                how = _check_reset_code(user, role, request.form.get('code'))
                if not how:
                    # One message for every failure (wrong, used, expired, locked, unknown ID).
                    flash('That code is not correct or has expired.', 'error')
                else:
                    db.execute('UPDATE users SET password_hash=?, must_change_password=0 WHERE id=?',
                               (hash_password(new), user['id']))
                    audit('user.forgot_password_reset', 'users', user['id'],
                          {'email': 'Password reset via email code',
                           'totp': 'Password reset via authenticator app code',
                           'backup': 'Password reset via backup code'}[how])
                    session.pop('reset_who', None)
                    flash('Your password has been reset. Please log in.', 'success')
                    return redirect(url_for(_RESET_LOGIN.get(role, 'auth.student_login')))
    return render_template('reset_password.html', role=role,
                           ident='the administrator account' if role == 'admin' else ident)


# --------------------------------------------------------------------------- #
# Public landing page
# --------------------------------------------------------------------------- #
@bp.route('/')
def landing():
    """Marketing / portal entry page with live institution stats."""
    user = current_user()
    if user:
        role = user.get('role')
        dest = {
            'student': 'student.dashboard',
            'teacher': 'teacher.dashboard',
            'hod': 'hod.dashboard',
            'dean': 'dean.dashboard',
            'admin': 'admin.dashboard',
        }.get(role)
        if dest:
            return redirect(url_for(dest))

    return render_template('landing.html', stats=_landing_stats())


def _landing_stats():
    def _count(sql, args=()):
        try:
            row = db.query(sql, args, one=True)
            return int(row['c']) if row and row['c'] is not None else 0
        except Exception:
            return 0

    students = _count(
        "SELECT COUNT(*) c FROM users WHERE role='student' AND is_active=1")
    faculty = _count(
        "SELECT COUNT(*) c FROM users WHERE role='teacher' AND is_active=1")
    subjects = _count(
        """SELECT COUNT(*) c FROM (
               SELECT DISTINCT subject_code FROM class_sessions
               WHERE is_deleted=0 AND subject_code IS NOT NULL AND TRIM(subject_code)<>''
           ) x""")
    # Feedback completion: submissions vs eligible slots (approx)
    eligible = _count(
        """SELECT COUNT(*) c FROM session_students ss
           JOIN class_sessions cs ON cs.id=ss.session_id AND cs.is_deleted=0
           JOIN users u ON u.id=ss.student_user_id AND u.is_active=1""")
    submitted = _count("SELECT COUNT(*) c FROM submissions")
    completion = 0
    if eligible > 0:
        completion = min(100, round(submitted * 100.0 / eligible))

    stats = {
        'students': students,
        'faculty': faculty,
        'subjects': subjects,
        'completion': completion,
    }
    return stats


def _render_landing_login(role, **extra):
    target = request.args.get('next') or request.form.get('next')
    return render_template('landing.html', stats=_landing_stats(),
                           login_role=role, login_values=request.form,
                           login_next=target if is_safe_next(target) else None, **extra)


# --------------------------------------------------------------------------- #
# Student
# --------------------------------------------------------------------------- #
def _clean_student_email(raw):
    """The typed college mail ID if it is well formed and on the college domain, else None."""
    email = (raw or '').strip().lower()
    if not email or len(email) > 254 or not _EMAIL_RE.match(email) or not is_college_email(email):
        return None
    return email


def _flash_bad_college_mail():
    domain = (current_app.config.get('STUDENT_EMAIL_DOMAIN') or '').strip().lower().lstrip('@')
    flash(f'Please enter your college mail ID (name@{domain or "adityauniversity.in"}).', 'error')


@bp.route('/student/login', methods=['GET', 'POST'])
def student_login():
    user = current_user()
    if user and user['role'] == 'student':
        return redirect(url_for('student.dashboard'))
    if request.method == 'POST':
        return redirect(url_for('auth.student_login'))
    return _render_landing_login('student')


def _email_login_allowed(action, email):
    browser = session.setdefault('otp_browser', secrets.token_urlsafe(24))
    per_address, per_browser = (5, 20) if action == 'send' else (10, 40)
    prefix = 'student-otp-' + action
    return (reserve_login_attempt(f'{prefix}-browser:{browser}', per_browser, 900, 900)
            and reserve_login_attempt(f'{prefix}-address:{email}', per_address, 900, 900))


@bp.route('/student/login/code', methods=['POST'])
def student_login_code_send():
    if session.get('uid'):
        return redirect(url_for('auth.student_login'))
    if not mailer.student_mails_enabled() or (not current_app.testing and not (
            os.getenv('MAIL_USER', '').strip() and os.getenv('MAIL_APP_PASSWORD', '').strip())):
        return _student_login_failed('Email sign-in is unavailable. Please continue with Microsoft.')
    email = _clean_student_email(request.form.get('student_email'))
    if (not email or not re.fullmatch('[a-z0-9]+@adityauniversity[.]in', email)
            or student_college_email(email.split('@')[0]) != email):
        _flash_bad_college_mail()
        return _render_landing_login('student', otp_step='email')
    known = db.query("SELECT id FROM users WHERE role='student' AND (LOWER(roll)=? OR LOWER(username)=?)",
                     (email.split('@')[0], email.split('@')[0]), one=True)
    if known and not mailer.student_mail_ok(known['id']):
        return _student_login_failed('Email sign-in is unavailable. Please continue with Microsoft.')
    pending = session.get('student_code') or {}
    if pending.get('email') != email or pending.get('until', 0) <= time.time():
        pending = {'email': email, 'challenge': secrets.token_urlsafe(24)}
    target = request.form.get('next')
    session['student_code'] = dict(pending, until=time.time() + verification.CODE_TTL_SECONDS,
                                   next=target if is_safe_next(target) else None)
    if _email_login_allowed('send', email):
        issued = verification.student_login_code(email, pending['challenge'])
        if issued:
            digits, digest = issued
            message = mailer.code_email(digits, verification.STUDENT_LOGIN,
                                        verification.CODE_TTL_SECONDS // 60)
            try:
                delivered = mailer.send_email(email, *message)
            except Exception:
                delivered = False
            if not delivered:
                db.execute('DELETE FROM email_codes WHERE purpose=? AND code_hash=?',
                           (verification.STUDENT_LOGIN, digest))
                logger.warning('Student login code delivery failed')
    flash('If your college email is eligible, check your inbox for a six-digit code. '
          'Use it in this browser within 10 minutes. Wait 60 seconds before resending.', 'info')
    return _render_landing_login('student', otp_step='verify', student_email=email)


@bp.route('/student/login/code/verify', methods=['POST'])
def student_login_code_verify():
    pending = session.get('student_code') or {}
    if (session.get('uid') or pending.get('until', 0) <= time.time()
            or not pending.get('challenge') or not pending.get('email')):
        return _student_login_failed('Start a new email sign-in to request a code.')
    email = pending['email']
    code = (request.form.get('code') or '').strip()
    student = None
    if _email_login_allowed('verify', email):
        digits = code if re.fullmatch('[0-9]{6}', code) else ''
        student = verification.student_login_code(email, pending['challenge'], digits)
    if not student:
        flash('The code is incorrect, expired or temporarily unavailable. Check the latest email.', 'error')
        return _render_landing_login('student', otp_step='verify', student_email=email)
    login_user(student)
    _grant_enrollment_proofs()
    audit('user.email_code_login', 'users', student['id'], 'Student signed in with a college email code')
    target = pending.get('next')
    return redirect(target if is_safe_next(target) else url_for('student.dashboard'))


@bp.route('/student/login/microsoft', methods=['POST'])
def student_login_microsoft():
    """'Continue with Microsoft' after typing the mail ID: Microsoft gets it as a hint."""
    email = _clean_student_email(request.form.get('student_email'))
    if not email:
        _flash_bad_college_mail()
        return _render_landing_login('student')
    return _begin_student_sso(request.form.get('next'), login_hint=email)


@bp.route('/student/devices/forget', methods=['POST'])
@role_required('student')
def student_forget_devices():
    """Remove every trusted device of the signed-in student (and this browser's cookie)."""
    user = current_user()
    removed = trusted_devices.revoke_all(user['id'])
    audit('user.trusted_devices_removed', 'users', user['id'],
          f'Student removed {removed} trusted device(s)')
    flash('All trusted devices were removed.', 'success')
    return trusted_devices.clear_cookie(redirect(url_for('account_security.index')))


def _student_sso_redirect_uri():
    return url_for('auth.student_sso_callback', _external=True)


def _student_login_failed(message):
    flash(message, 'error')
    return redirect(url_for('auth.student_login'))


def _begin_student_sso(target, login_hint=None):
    """Start the Microsoft sign-in, optionally pre-filling the typed college e-mail.

    The single place that creates the state/nonce and the redirect target for the student
    Microsoft flow; both ``/student/sso/start`` and ``/student/login/microsoft`` use it.
    """
    if not sso.student_microsoft_ready():
        return _student_login_failed(
            'Microsoft sign-in is not available right now. Please contact the administrator.')
    state = secrets.token_urlsafe(24)
    nonce = secrets.token_urlsafe(24)
    session.setdefault('ms_browser', secrets.token_urlsafe(24))
    session['student_sso'] = {'expires': time.time() + 600, 'state': state, 'nonce': nonce,
                              'next': target if is_safe_next(target) else None}
    return redirect(sso.authorize_url(sso.MICROSOFT, _student_sso_redirect_uri(), state, nonce,
                                      login_hint=login_hint))


@bp.route('/student/sso/start')
def student_sso_start():
    """Send the student to the college Microsoft sign-in page."""
    user = current_user()
    if user and user['role'] == 'student' and not request.args.get('reauth'):
        return redirect(url_for('student.dashboard'))
    return _begin_student_sso(request.args.get('next'))


def _student_by_identity(identity):
    return db.query(
        "SELECT id, role, username, name FROM users WHERE microsoft_identity=? "
        "AND role='student' AND is_active=1 AND roll<>'' AND microsoft_provisioned_roll=roll",
        (identity,), one=True)


def _link_college_student(identity, claims):
    """First login only. The college reserves roll-based sign-in names for students."""
    upn = claims.get('upn', claims.get('preferred_username'))
    if not isinstance(upn, str) or not upn.isascii():
        return None
    roll, _, domain = upn.lower().partition('@')
    if (not re.fullmatch('[a-z0-9]+', roll) or domain != 'adityauniversity.in'
            or student_college_email(roll) != upn.lower()
            or str(claims.get('acct', '0')) != '0'
            or claims.get('idp', claims['iss']) not in (
                claims['iss'], f"https://sts.windows.net/{claims['tid']}/")):
        return None
    rows = db.query("SELECT id, roll FROM users WHERE role='student' AND UPPER(TRIM(roll))=?",
                    (roll.upper(),))
    if len(rows) != 1 or session.get('uid') not in (None, rows[0]['id']):
        return None
    student = rows[0]
    email = upn.lower()
    # A competing callback can win either the student row or the unique object ID.
    # Never overwrite a different binding, including one on an inactive account.
    try:
        db.execute(
            "UPDATE users SET microsoft_identity=?, microsoft_provisioned_roll=roll, "
            "email=?, email_verified=1 WHERE id=? AND role='student' AND is_active=1 "
            "AND roll=? AND (microsoft_identity IS NULL OR microsoft_identity=?) "
            "AND microsoft_provisioned_roll IS NULL "
            "AND (email IS NULL OR email='' OR LOWER(email)=?) "
            "AND NOT EXISTS (SELECT 1 FROM users WHERE id<>? AND "
            "(microsoft_identity=? OR LOWER(email)=? OR (role='student' AND UPPER(TRIM(roll))=?)))",
            (identity, email, student['id'], student['roll'], identity, email,
             student['id'], identity, email, roll.upper()))
    except Exception as exc:
        db.get_db().rollback()
        if (getattr(exc, 'sqlstate', None) != '23505'
                and getattr(exc, 'sqlite_errorname', None) != 'SQLITE_CONSTRAINT_UNIQUE'):
            raise
        return None
    linked = _student_by_identity(identity)
    return linked if linked and linked['id'] == student['id'] else None


@bp.route('/student/sso/callback')
def student_sso_callback():
    """Verify Microsoft and resolve the bound identity or establish its first link."""
    pending = session.pop('student_sso', None) or {}
    if (pending.get('expires', 0) <= time.time() or not session.get('ms_browser')
            or not sso.student_microsoft_ready()
            or not sso.matches_state(pending.get('state'), request.args.get('state'))):
        return _student_login_failed('That sign-in link has expired. Please try again.')
    browser_key = 'student-sso-browser:' + session['ms_browser']
    identity_key = None

    def locked(seconds):
        return _student_login_failed(
            f'Too many failed attempts. Please try again in {seconds} seconds.')

    def fail(message):
        for key in (browser_key, identity_key):
            if key:
                register_login_failure(key, current_app.config['LOGIN_MAX_ATTEMPTS'],
                                       current_app.config['LOGIN_LOCKOUT_SECONDS'])
        return _student_login_failed(message)

    remaining = login_locked(browser_key)
    if remaining:
        return locked(remaining)
    if request.args.get('error'):
        return _student_login_failed('Sign-in was cancelled. Please try again.')
    code = request.args.get('code') or ''
    if not code:
        return _student_login_failed('Sign-in did not complete. Please try again.')
    try:
        claims = sso.fetch_claims(sso.MICROSOFT, code, _student_sso_redirect_uri())
        identity = sso.verified_student_identity(claims, pending['nonce'])
    except sso.SSOError as exc:
        return fail(str(exc))
    # A verified object ID remains stable across browsers and shared networks.
    identity_key = 'student-sso-identity:' + identity
    remaining = login_locked(identity_key)
    if remaining:
        return locked(remaining)
    student = _student_by_identity(identity)
    if not student:
        student = _link_college_student(identity, claims)
    if not student or session.get('uid') not in (None, student['id']):
        return fail('No active student record is linked to this Microsoft account. '
                    'Please contact your department.')
    clear_login_failures(browser_key)
    clear_login_failures(identity_key)
    login_user(student)
    # Microsoft has just proved who this is, so the authenticator setup needs no password or
    # e-mailed code. The proof expires after AUTH_SETUP_PROOF_SECONDS.
    _grant_enrollment_proofs()
    audit('user.microsoft_login', 'users', student['id'], 'Student signed in with Microsoft')
    flash('Welcome!', 'success')
    nxt = pending.get('next')
    return redirect(nxt if is_safe_next(nxt) else url_for('student.dashboard'))


@bp.route('/scan-login', methods=['POST'])
def scan_login():
    """ID-card scan login is retired: students sign in with Microsoft only."""
    return jsonify(ok=False, fallback=True,
                   message='Please sign in with your college Microsoft account.')


# --------------------------------------------------------------------------- #
# Admin
# --------------------------------------------------------------------------- #
@bp.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    user = current_user()
    if user and user['role'] == 'admin':
        return redirect(url_for('admin.dashboard'))
    if request.method == 'POST':
        email = (request.form.get('email') or '').strip().lower()
        password = request.form.get('password') or ''
        if not email or not password:
            flash('Email and password are required.', 'error')
        else:
            resp = _login_attempt('admin', email, password, 'admin.dashboard')
            if resp:
                return resp
    return _render_landing_login('admin')


# --------------------------------------------------------------------------- #
# Teacher
# --------------------------------------------------------------------------- #
@bp.route('/teacher/login', methods=['GET', 'POST'])
def teacher_login():
    flash('Faculty sign-in is no longer available.', 'info')
    return redirect(url_for('auth.landing'))


# --------------------------------------------------------------------------- #
# HOD
# --------------------------------------------------------------------------- #
@bp.route('/hod/login', methods=['GET', 'POST'])
def hod_login():
    user = current_user()
    if user and user['role'] == 'hod':
        return redirect(url_for('hod.dashboard'))
    if request.method == 'POST':
        emp = (request.form.get('emp_code') or '').strip()
        password = request.form.get('password') or ''
        if not emp or not password:
            flash('Employee code and password are required.', 'error')
        else:
            # Importer stores employee_id uppercased in emp_code/username
            resp = _login_attempt('hod', emp.strip().upper(), password, 'hod.dashboard')
            if resp:
                return resp
    return _render_landing_login('hod')


# --------------------------------------------------------------------------- #
# Dean
# --------------------------------------------------------------------------- #
@bp.route('/dean/login', methods=['GET', 'POST'])
def dean_login():
    user = current_user()
    if user and user['role'] == 'dean':
        return redirect(url_for('dean.dashboard'))
    if request.method == 'POST':
        emp = (request.form.get('emp_code') or '').strip()
        password = request.form.get('password') or ''
        if not emp or not password:
            flash('Employee code and password are required.', 'error')
        else:
            resp = _login_attempt('dean', emp.strip().upper(), password, 'dean.dashboard')
            if resp:
                return resp
    return _render_landing_login('dean')


# --------------------------------------------------------------------------- #
# Logout / password change
# --------------------------------------------------------------------------- #
@bp.post('/logout')
def logout():
    logout_user()
    flash('You have been logged out.', 'success')
    return redirect(url_for('auth.landing'))


@bp.route('/change-password', methods=['GET', 'POST'])
@role_required('student', 'teacher', 'admin', 'hod', 'dean')
def change_password():
    user = current_user()
    if user['role'] == 'student':
        flash('Student password changes are not available here. Manage your authenticator in Security.',
              'info')
        return redirect(url_for('account_security.index'))
    if user['role'] in _FIRST_LOGIN_ROLES and _setup_on() and _photo_step_pending(user):
        return redirect(_step_url(user, 'photo'))      # the photo step comes first
    if (user['role'] in ('hod', 'dean') and not user.get('onboarding_complete')
            and user.get('must_change_password')):
        return redirect(_step_url(user, 'email'))      # HOD / Dean: verify the e-mail first
    if request.method == 'POST':
        from_profile = request.form.get('from') == 'profile' and user['role'] in (
            'teacher', 'hod', 'dean')
        current = request.form.get('current_password') or ''
        new = request.form.get('new_password') or ''
        confirm = request.form.get('confirm_password') or ''
        row = db.query('SELECT password_hash FROM users WHERE id=?', (user['id'],), one=True)
        if not verify_password(row['password_hash'], current):
            flash('Your current password is incorrect.', 'error')
        elif len(new) < 8:
            flash('New password must be at least 8 characters.', 'error')
        elif new != confirm:
            flash('The new passwords do not match.', 'error')
        elif user['role'] == 'teacher' and new == current_app.config['DEFAULT_TEACHER_PASSWORD']:
            flash('Please choose a new password — not the default one.', 'error')
        else:
            db.execute('UPDATE users SET password_hash=?, must_change_password=0 WHERE id=?',
                       (hash_password(new), user['id']))
            flash('Your password has been updated.', 'success')
            if from_profile:
                return redirect(url_for('photos.profile'))
            home = _home_for(user['role'])
            return redirect(url_for(home))
        if from_profile:
            return redirect(url_for('photos.profile'))
    return render_template('change_password.html',
                           step_label=(_step_label(user, 'password')
                                       if user.get('must_change_password') else None))
