"""Application factory and configuration for the Faculty Feedback System."""
import logging
import os
import secrets

from flask import Flask, Request, current_app, g, request, session, render_template

from . import authenticator as _authenticator
from . import db as db_module
from . import semester_lifecycle

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Load secrets from a local ``.env`` file (never committed).  Real environment
# variables always win, so Vercel / server settings override the file.
try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(BASE_DIR, '.env'), override=False)
except ImportError:  # python-dotenv is optional at runtime
    pass


def is_production():
    """True on Vercel or when APP_ENV=production."""
    return bool(os.environ.get('VERCEL')) or \
        os.environ.get('APP_ENV', '').lower() == 'production'
# The timetable workbook ships under two names: the documented one, and the name the
# file has in the repository.  The documented name wins when both exist.  FEEDBACK_XLSX
# still overrides everything.
DEFAULT_XLSX_NAMES = (
    'III_semester_Student_timetable_detailed_report.xlsx',
    'III semester Student timetable detailed report (3).xlsx',
)


def _default_xlsx_path(base_dir=BASE_DIR):
    """First existing workbook in ``base_dir``; the documented path when none exists."""
    for name in DEFAULT_XLSX_NAMES:
        path = os.path.join(base_dir, name)
        if os.path.exists(path):
            return path
    return os.path.join(base_dir, DEFAULT_XLSX_NAMES[0])


DEFAULT_XLSX = _default_xlsx_path()


def _load_or_create_secret_key(base_dir):
    """Persist a generated secret so sessions survive restarts.

    An explicit SECRET_KEY environment variable always wins (production).
    """
    env = os.environ.get('SECRET_KEY')
    if env:
        if is_production() and len(env) < 32:
            raise RuntimeError('SECRET_KEY must be at least 32 characters in production.')
        return env
    if is_production():
        # Never fall back to a generated key in production: sessions would
        # silently break and a file-based key could leak.
        raise RuntimeError('SECRET_KEY is not set. Add it to the environment variables.')
    instance = os.path.join(base_dir, 'instance')
    path = os.path.join(instance, 'secret_key')
    try:
        os.makedirs(instance, exist_ok=True)
        if os.path.exists(path):
            with open(path, 'r', encoding='utf-8') as fh:
                value = fh.read().strip()
            if value:
                return value
        value = secrets.token_hex(32)
        with open(path, 'w', encoding='utf-8') as fh:
            fh.write(value)
        return value
    except OSError:
        # Read-only filesystem (e.g. Vercel serverless): use an ephemeral key.
        # Set SECRET_KEY in the environment for production so sessions survive.
        return secrets.token_hex(32)


# Admin pages whose uploads have NO size limit (the college photo sheet is a
# large Excel file full of pictures).  Every other route keeps MAX_UPLOAD_MB.
UNLIMITED_UPLOAD_PATHS = frozenset({'/admin/photos/import'})
_NOT_SET = object()


class AppRequest(Request):
    """Request whose body-size limit is MAX_CONTENT_LENGTH, except on the
    pages listed in UNLIMITED_UPLOAD_PATHS (no limit).  Works on Flask 3.0+."""

    @property
    def max_content_length(self):
        override = self.__dict__.get('_max_content_length_override', _NOT_SET)
        if override is not _NOT_SET:
            return override
        if self.path in UNLIMITED_UPLOAD_PATHS:
            return None
        return current_app.config.get('MAX_CONTENT_LENGTH')

    @max_content_length.setter
    def max_content_length(self, value):
        self.__dict__['_max_content_length_override'] = value


def create_app(config=None):
    app = Flask(__name__)
    app.request_class = AppRequest

    app.config.update(
        # --- storage -------------------------------------------------------
        DATABASE=os.environ.get('FEEDBACK_DB', os.path.join(BASE_DIR, 'feedback.db')),
        # Supabase / PostgreSQL: set this to the pooled connection string and the
        # app uses Postgres instead of SQLite automatically.
        DATABASE_URL=(os.environ.get('DATABASE_URL')
                      or os.environ.get('SUPABASE_DB_URL')),
        XLSX_PATH=os.environ.get('FEEDBACK_XLSX', DEFAULT_XLSX),
        # 1 = importing a student's next semester is refused until their previous semester
        # is archived; 0 (default) = only a warning, so existing workflows keep working.
        ENFORCE_ARCHIVE_BEFORE_PROMOTION=os.environ.get(
            'ENFORCE_ARCHIVE_BEFORE_PROMOTION', '0').strip().lower() in ('1', 'true', 'yes'),
        # --- security ------------------------------------------------------
        SECRET_KEY=_load_or_create_secret_key(BASE_DIR),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE='Lax',
        # Secure cookies are on by default in production (HTTPS).
        SESSION_COOKIE_SECURE=os.environ.get(
            'SESSION_COOKIE_SECURE', '1' if is_production() else '0') == '1',
        # --- bootstrap credentials (only used when the DB has no admins) ----
        ADMIN_EMAIL=os.environ.get('ADMIN_EMAIL'),
        ADMIN_PASSWORD=os.environ.get('ADMIN_PASSWORD'),
        DEFAULT_TEACHER_PASSWORD=os.environ.get('DEFAULT_TEACHER_PASSWORD', 'teacher@123'),
        DEFAULT_STUDENT_PASSWORD=os.environ.get('DEFAULT_STUDENT_PASSWORD', 'student@123'),
        # Earlier shared defaults that are still detected (comma-separated, no commas inside a value).
        PREVIOUS_DEFAULT_STUDENT_PASSWORDS=[p for p in os.environ.get(
            'PREVIOUS_DEFAULT_STUDENT_PASSWORDS', '').split(',') if p],
        # Students confirm their e-mail with the college address <roll>@<this domain>.
        # Empty disables the restriction (any address is then accepted, as before).
        STUDENT_EMAIL_DOMAIN=os.environ.get('STUDENT_EMAIL_DOMAIN', 'adityauniversity.in'),
        AUTO_IMPORT=os.environ.get('AUTO_IMPORT', '1') == '1',
        # --- misc ----------------------------------------------------------
        MAX_CONTENT_LENGTH=int(os.environ.get('MAX_UPLOAD_MB', '10')) * 1024 * 1024,
        # Student ID-card scan logs in directly (no password prompt).
        SCAN_LOGIN=os.environ.get('SCAN_LOGIN', '1') == '1',
        # ...but only while the student is still on the shared default password;
        # students with a personal password are asked for it after scanning.
        SCAN_LOGIN_ONLY_DEFAULT=os.environ.get('SCAN_LOGIN_ONLY_DEFAULT', '1') == '1',
        LOGIN_MAX_ATTEMPTS=int(os.environ.get('LOGIN_MAX_ATTEMPTS', '8')),
        LOGIN_LOCKOUT_SECONDS=int(os.environ.get('LOGIN_LOCKOUT_SECONDS', '300')),
        # --- student authenticator (TOTP) ----------------------------------
        # Fernet key(s) that encrypt TOTP secrets at rest. Comma-separated,
        # newest first, to allow rotation. Deliberately NOT derived from
        # SECRET_KEY, so rotating SECRET_KEY cannot lock students out.
        TOTP_ENCRYPTION_KEY=os.environ.get('TOTP_ENCRYPTION_KEY'),
        OTP_MAX_ATTEMPTS=int(os.environ.get('OTP_MAX_ATTEMPTS', '5')),
        OTP_LOCKOUT_SECONDS=int(os.environ.get('OTP_LOCKOUT_SECONDS', '900')),
        # Which roles must enrol an authenticator, and the date each becomes mandatory.
        # Default: students only (the behaviour before the all-roles upgrade). Example:
        #   AUTHENTICATOR_ENFORCE_ROLES=student,teacher,hod,dean
        #   AUTHENTICATOR_GRACE_UNTIL=teacher=2026-12-31,hod=2026-12-31,dean=2026-12-31
        # Admin enforcement is refused until the Admin recovery procedure exists.
        AUTHENTICATOR_ENFORCE_ROLES=_authenticator.enforce_roles_from_env(
            os.environ.get('AUTHENTICATOR_ENFORCE_ROLES')),
        AUTHENTICATOR_GRACE_UNTIL=_authenticator.grace_from_env(
            os.environ.get('AUTHENTICATOR_GRACE_UNTIL')),
        # Per-IP cap on lost-device recovery requests (per 15 minutes) before a lockout.
        LOST_DEVICE_IP_MAX_ATTEMPTS=int(os.environ.get('LOST_DEVICE_IP_MAX_ATTEMPTS', '10')),
        # Lost-device recovery lock (Student/Teacher/HOD/Dean; never Admin): this many wrong
        # recovery codes within the window lock recovery (not sign-in) for the lock time.
        RECOVERY_MAX_ATTEMPTS=int(os.environ.get('RECOVERY_MAX_ATTEMPTS', '5')),
        RECOVERY_LOCK_SECONDS=int(os.environ.get('RECOVERY_LOCK_SECONDS', '7200')),
        RECOVERY_FAILURE_WINDOW_SECONDS=int(os.environ.get('RECOVERY_FAILURE_WINDOW_SECONDS', '900')),
        RECOVERY_IP_START_MAX=int(os.environ.get('RECOVERY_IP_START_MAX', '10')),
        RECOVERY_IP_CODE_MAX=int(os.environ.get('RECOVERY_IP_CODE_MAX', '15')),
        RECOVERY_MAIL_MAX=int(os.environ.get('RECOVERY_MAIL_MAX', '3')),
        JSON_SORT_KEYS=False,
        # Let browsers cache CSS/JS/logo so they are not re-fetched (each fetch
        # is a serverless call) on every page.
        SEND_FILE_MAX_AGE_DEFAULT=int(os.environ.get('STATIC_MAX_AGE', '86400')),
    )

    if config:
        app.config.update(config)
    if not app.config.get('TOTP_ENCRYPTION_KEY'):
        # Logs the fact only, never a key value. Authenticator setup fails closed.
        logging.getLogger(__name__).warning(
            'TOTP_ENCRYPTION_KEY is not set: student authenticator setup is unavailable. '
            'Set it before students are asked to set up an authenticator app.')
    from .authenticator import ADMIN_ENFORCEMENT_ALLOWED, _parse_roles
    if ('admin' in _parse_roles(app.config.get('AUTHENTICATOR_ENFORCE_ROLES'))
            and not ADMIN_ENFORCEMENT_ALLOWED):
        logging.getLogger(__name__).warning(
            'AUTHENTICATOR_ENFORCE_ROLES lists admin, but Admin enforcement is disabled until '
            'the Admin recovery procedure is implemented. Admins can still enrol voluntarily.')
    if not app.config.get('DEFAULT_STUDENT_PASSWORD'):
        # Without it, shared-default detection cannot match anything. Logs the fact only.
        logging.getLogger(__name__).warning(
            'DEFAULT_STUDENT_PASSWORD is empty: shared-default detection for students is '
            'disabled. Set it to the value used when student accounts were created.')

    # Templates/static live inside the package.
    app.template_folder = os.path.join(os.path.dirname(__file__), 'templates')
    app.static_folder = os.path.join(os.path.dirname(__file__), 'static')

    _static_versions = {}

    @app.url_defaults
    def _version_static_urls(endpoint, values):
        """Append ?v=<content hash> to /static URLs.

        Browsers cache CSS/JS for a day or more. Without a version in the URL a
        phone can keep running an OLD app.js/app.css against a NEW page after a
        deployment (e.g. the form builder not sending the deadline). A changed
        file gets a new URL, so every device loads the fresh copy. The hash is
        taken from the file contents (not its timestamp, which serverless hosts
        may fix) and cached per process.
        """
        if endpoint != 'static' or 'v' in values:
            return
        filename = values.get('filename')
        if not filename:
            return
        ver = _static_versions.get(filename)
        if ver is None:
            import hashlib
            try:
                with open(os.path.join(app.static_folder, filename), 'rb') as fh:
                    ver = hashlib.md5(fh.read()).hexdigest()[:10]
            except OSError:
                ver = ''
            _static_versions[filename] = ver
        if ver:
            values['v'] = ver

    db_module.init_app(app)

    from .security import init_csrf
    init_csrf(app)

    # Blueprints
    from .auth import bp as auth_bp
    from .admin import bp as admin_bp
    from .hod import bp as hod_bp
    from .dean import bp as dean_bp
    from .student import bp as student_bp
    from .teacher import bp as teacher_bp
    from .photos import bp as photos_bp
    from .second_faculty import bp as second_faculty_bp
    from .hod_feedback import bp as hod_feedback_bp
    from .account_security import bp as account_security_bp
    from .lost_device import bp as lost_device_bp
    from .teacher_report import bp as teacher_report_bp
    from .summary_excel import bp as summary_excel_bp

    from . import form_tickets  # Register ticket routes on the HOD and Dean blueprints.
    app.register_blueprint(auth_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(student_bp)
    app.register_blueprint(teacher_bp)
    app.register_blueprint(hod_bp)
    app.register_blueprint(dean_bp)
    app.register_blueprint(photos_bp)
    app.register_blueprint(second_faculty_bp)
    app.register_blueprint(hod_feedback_bp)
    app.register_blueprint(account_security_bp)
    app.register_blueprint(lost_device_bp)
    app.register_blueprint(teacher_report_bp)
    app.register_blueprint(summary_excel_bp)
    from .faculty_directory import bp as faculty_directory_bp
    app.register_blueprint(faculty_directory_bp)
    from .dev_suggestions import bp as dev_suggestions_bp
    app.register_blueprint(dev_suggestions_bp)
    from .people import bp as people_bp
    app.register_blueprint(people_bp)

    @app.cli.command('deliver-opening-mail')
    def deliver_opening_mail():
        """Process one ready batch. Run periodically for unattended delivery."""
        import click
        from .form_open_mail import process_queue
        base = os.environ.get('APP_BASE_URL', '').strip()
        if not base.startswith('https://'):
            raise click.ClickException('Set APP_BASE_URL to the HTTPS portal URL.')
        with app.test_request_context('/', base_url=base):
            result = process_queue()
        click.echo(f"Processed {result['processed']} queued form(s).")

    @app.route('/favicon.ico')
    def favicon():
        # Browsers always request /favicon.ico; serve the logo (cached) instead
        # of waking the function just to return a 404.
        resp = app.send_static_file('img/favicon.ico')
        resp.headers['Cache-Control'] = 'public, max-age=604800'
        return resp

    @app.before_request
    def _close_expired_forms():
        # Forms close themselves once their deadline passes (no cron needed).
        if request.endpoint == 'static':
            return
        try:
            from . import services
            services.close_expired_forms()
        except Exception:
            app.logger.exception('Deadline sweep failed')

    _register_jinja(app)
    _register_error_handlers(app)
    _register_security_headers(app)
    from .seo import init_seo
    init_seo(app)

    # Ensure schema exists and, on a brand-new database, import the timetable.
    with app.app_context():
        db_module.run_migrations(db_module.database_target(app))
        if app.config.get('AUTO_IMPORT'):
            from .import_data import bootstrap_if_empty
            bootstrap_if_empty(app)

    return app


def _register_security_headers(app):
    @app.after_request
    def _headers(resp):
        resp.headers.setdefault('X-Content-Type-Options', 'nosniff')
        resp.headers.setdefault('X-Frame-Options', 'DENY')
        resp.headers.setdefault('Referrer-Policy', 'same-origin')
        resp.headers.setdefault('Permissions-Policy', 'geolocation=(), microphone=()')
        if is_production():
            resp.headers.setdefault('Strict-Transport-Security',
                                    'max-age=31536000; includeSubDomains')
        if request.endpoint and request.endpoint.startswith('admin.') or \
                request.endpoint in ('auth.change_password',):
            resp.headers.setdefault('Cache-Control', 'no-store')
        return resp


def _register_jinja(app):
    from .security import csrf_token

    @app.context_processor
    def inject_globals():
        from .auth import current_user
        from .mailer import student_mails_enabled, student_mail_ok
        user = current_user()
        dean_scope = None
        if user and user['role'] == 'dean':
            try:
                from .security import dean_working_department, scoped_branches
                dean_scope = {'options': scoped_branches(user, all_departments=True),
                              'current': dean_working_department(user)}
            except Exception:       # never let the picker break a page (or an error page)
                dean_scope = None
        hod_release_notices = []
        if user and user['role'] == 'hod':
            try:
                from . import hod_release
                hod_release_notices = hod_release.release_notices(user)
            except Exception:       # a notification must never break a page
                hod_release_notices = []
        admin_unarchive_pending = 0
        if user and user['role'] == 'admin':
            try:
                from . import unarchive_requests
                admin_unarchive_pending = unarchive_requests.pending_count(db_module.get_db())
            except Exception:       # a notification must never break a page
                admin_unarchive_pending = 0
        return {
            'student_mails_enabled': student_mails_enabled,
            'student_mail_ok': student_mail_ok,
            'csrf_token': csrf_token,
            'current_user': user,
            'dean_scope': dean_scope,
            'hod_release_notices': hod_release_notices,
            'admin_unarchive_pending': admin_unarchive_pending,
            'status_labels': {
                'draft': 'Draft',
                'open': 'Published / Open',
                'closed': 'Closed',
                'archived': 'Archived',
            },
        }

    @app.template_filter('deadline')
    def deadline_filter(value):
        from . import services
        return services.format_deadline(value)

    @app.template_filter('deadline_input')
    def deadline_input_filter(value):
        from . import services
        return services.deadline_input_value(value)

    @app.template_filter('natural_sort')
    def natural_sort(values):
        """Sort so 'Time Table-2' comes before 'Time Table-10'."""
        import re
        return sorted(values, key=lambda v: [int(p) if p.isdigit() else p.lower()
                                             for p in re.split(r'(\d+)', str(v or ''))])

    @app.template_filter('pct')
    def pct(value, total):
        if not total:
            return 0
        return round(value * 100.0 / total, 1)


def _register_error_handlers(app):
    @app.errorhandler(403)
    def forbidden(_e):
        from .auth import current_user
        return render_template('error.html', code=403,
                               message='You are not authorised to view this page.',
                               user=current_user()), 403

    @app.errorhandler(404)
    def not_found(_e):
        from .auth import current_user
        return render_template('error.html', code=404,
                               message='The page you requested was not found.',
                               user=current_user()), 404

    @app.errorhandler(semester_lifecycle.LifecycleError)
    def semester_archived(exc):
        """Any feedback work aimed at an archived semester ends here as a clean 409
        (JSON for fetch/XHR callers, an error page otherwise); no trace is exposed."""
        from flask import jsonify, request
        from .auth import current_user
        message = str(exc) or semester_lifecycle.ARCHIVED_MESSAGE
        wants_json = (request.is_json or request.headers.get('X-Requested-With') ==
                      'XMLHttpRequest' or request.accept_mimetypes.best == 'application/json')
        if wants_json:
            return jsonify(ok=False, errors=[message]), 409
        return render_template('error.html', code=409, message=message,
                               user=current_user()), 409

    @app.errorhandler(500)
    def server_error(_e):
        from .auth import current_user
        return render_template('error.html', code=500,
                               message='Something went wrong. Please try again.',
                               user=current_user()), 500
