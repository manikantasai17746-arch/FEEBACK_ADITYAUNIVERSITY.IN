"""Outgoing e-mail over SMTP.

The recipient can be on **any** provider (Gmail, Outlook/Hotmail/Office 365,
Yahoo, a university domain, ...): SMTP delivers to any valid address.  What is
configurable is the *sending* account:

* ``MAIL_USER``          the sending address
* ``MAIL_APP_PASSWORD``  an app password for that account (not the normal one)
* ``MAIL_FROM_NAME``     display name, default "Aditya University Feedback"
* ``MAIL_PROVIDER``      ``gmail`` (default) or ``outlook`` (also ``office365``);
                         picks the right SMTP host/port/security automatically
* ``SMTP_HOST`` / ``SMTP_PORT``  optional explicit override for any other server
                         (port 465 = SSL, anything else = STARTTLS)

Presets: gmail -> smtp.gmail.com:465 (SSL), outlook -> smtp.office365.com:587
(STARTTLS).

When no mail account is configured and the app is NOT running on Vercel, the
message is printed to the server console instead, so the flow can be tried
locally.  On Vercel an unconfigured mailer simply reports failure (codes are
never written to the logs there).
"""
from contextlib import contextmanager, ExitStack
from functools import partial
import logging
import os
import threading
import re
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from datetime import datetime, timedelta, timezone
from flask import has_app_context

log = logging.getLogger(__name__)

# ---- Daily e-mail limit ----------------------------------------------------------------
# Every real outgoing message (admin, HOD, Dean, student, codes and notices) counts toward one
# shared daily quota. When the quota is used up, sending stops until 9 AM India time, and the
# count starts again from 0 for the new window.
MAIL_DAILY_LIMIT = 450
MAIL_RESET_HOUR = 9
_IST = timezone(timedelta(hours=5, minutes=30))

PROVIDERS = {
    'gmail': ('smtp.gmail.com', 465),
    'outlook': ('smtp.office365.com', 587),
    'office365': ('smtp.office365.com', 587),
    'hotmail': ('smtp.office365.com', 587),
}

_LOCAL_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+$")
_LABEL_RE = re.compile(r'^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$')


# Invisible characters that come along when an address is copied and pasted.
_HIDDEN_RE = re.compile(r'[\u200b-\u200f\u202a-\u202e\u2060\u2066-\u2069\ufeff]')


def clean_email(value):
    """Return the trimmed, lower-cased address, or '' when it is not valid.

    Accepts any real domain (gmail.com, outlook.com, hotmail.com, yahoo.com,
    a college domain, internationalised domains...).  Rejects spaces, missing
    parts, display-name tricks and header-injection characters.
    """
    addr = _HIDDEN_RE.sub('', value or '').strip()
    if not addr or len(addr) > 254 or any(c in addr for c in ' \t\r\n<>,;"()'):
        return ''
    local, sep, domain = addr.rpartition('@')
    if not sep or not local or len(local) > 64 or not _LOCAL_RE.match(local):
        return ''
    if local.startswith('.') or local.endswith('.') or '..' in local:
        return ''
    try:
        ascii_domain = domain.encode('idna').decode('ascii')
    except UnicodeError:
        return ''
    labels = ascii_domain.split('.')
    if len(labels) < 2 or not all(_LABEL_RE.match(x) for x in labels):
        return ''
    return f'{local}@{domain.lower()}'


_failure = threading.local()


def last_failure():
    """Plain-words reason the most recent send_email() in this thread failed ('' if it did not)."""
    return getattr(_failure, 'reason', '')


def _failure_reason(exc):
    """Safe, address-free reason for an SMTP failure. Never includes server text."""
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return 'the sender mail account rejected the login (check MAIL_USER / MAIL_APP_PASSWORD)'
    text = str(getattr(exc, 'smtp_error', b'') or exc).lower()
    if any(w in text for w in ('limit', 'quota', 'exceeded', 'too many')):
        return 'the sender mail account reached its sending limit; try again later'
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return 'the mail server refused this recipient address'
    if isinstance(exc, (smtplib.SMTPServerDisconnected, OSError)):
        return 'the mail server could not be reached'
    return 'the mail server rejected the message'


def _transient(exc):
    return isinstance(exc, (smtplib.SMTPServerDisconnected, TimeoutError, ConnectionError))


def is_valid_email(value):
    return bool(clean_email(value))


def student_mails_enabled():
    """Master switch for every e-mail sent to students.

    The admin's choice on the dashboard wins; until one is saved, STUDENT_MAILS=on|off decides.

    Notices, reminders and the 6-digit login/verification codes all honour it.  When the
    variable is not set, mail to students is OFF on the live site (the SMTP quota is far
    smaller than the student body) and ON while testing.
    """
    from flask import current_app, has_app_context
    if has_app_context():
        from . import db
        row = db.query('SELECT student_mails FROM mail_settings WHERE id=1', one=True)
        if row and row['student_mails'] is not None:
            return bool(row['student_mails'])
    value = os.environ.get('STUDENT_MAILS')
    if value is None or not value.strip():
        return bool(has_app_context() and current_app.testing)
    return value.strip().lower() in ('1', 'on', 'true', 'yes', 'enabled')


def mail_pairs():
    """Allowed (branch_id, semester_id) pairs; None means every class may be mailed."""
    from flask import has_app_context
    if not has_app_context():
        return None
    from . import db
    pairs = {(r['branch_id'], r['semester_id'])
             for r in db.query('SELECT branch_id, semester_id FROM mail_semesters')}
    return pairs or None


def mail_branch_ids():
    """Departments that have at least one allowed semester; None means every department."""
    pairs = mail_pairs()
    return None if pairs is None else {b for b, _ in pairs}


def students_per_term():
    """{(branch_id, semester_id): number of distinct active students in those classes}"""
    from . import db
    rows = db.query("""SELECT t.branch_id AS branch_id, t.semester_id AS semester_id,
                              COUNT(DISTINCT ss.student_user_id) AS n
                       FROM session_students ss
                       JOIN users u ON u.id=ss.student_user_id AND u.is_active=1
                       JOIN class_sessions cs ON cs.id=ss.session_id
                       JOIN timetables t ON t.id=cs.timetable_id
                       GROUP BY t.branch_id, t.semester_id""")
    return {(r['branch_id'], r['semester_id']): r['n'] for r in rows}


def students_per_branch():
    """{branch_id: number of distinct active students in that department's classes}"""
    from . import db
    rows = db.query("""SELECT t.branch_id AS branch_id, COUNT(DISTINCT ss.student_user_id) AS n
                       FROM session_students ss
                       JOIN users u ON u.id=ss.student_user_id AND u.is_active=1
                       JOIN class_sessions cs ON cs.id=ss.session_id
                       JOIN timetables t ON t.id=cs.timetable_id
                       GROUP BY t.branch_id""")
    return {r['branch_id']: r['n'] for r in rows}


def branch_mail_ok(branch_id):
    """May students of this department be e-mailed?  (global switch + allowed semesters)"""
    if not student_mails_enabled():
        return False
    pairs = mail_pairs()
    return pairs is None or any(b == branch_id for b, _ in pairs)


def student_mail_ok(student_id):
    """May this student be e-mailed?  One of their (department, semester) pairs must be allowed."""
    if not student_mails_enabled():
        return False
    pairs = mail_pairs()
    if pairs is None:
        return True
    from . import db
    rows = db.query("""SELECT DISTINCT t.branch_id, t.semester_id FROM session_students ss
                       JOIN class_sessions cs ON cs.id=ss.session_id
                       JOIN timetables t ON t.id=cs.timetable_id
                       WHERE ss.student_user_id=?""", (student_id,))
    return any((r['branch_id'], r['semester_id']) in pairs for r in rows)


def mute_for(role, user_id=None):
    """True when a notice to this user must not be sent (a student whose mail is off)."""
    if role != 'student':
        return False
    return not (student_mail_ok(user_id) if user_id else student_mails_enabled())


def is_configured():
    return bool(os.environ.get('MAIL_USER') and os.environ.get('MAIL_APP_PASSWORD'))


def _smtp_target():
    """(host, port) from SMTP_HOST/SMTP_PORT, else the MAIL_PROVIDER preset."""
    provider = (os.environ.get('MAIL_PROVIDER') or 'gmail').strip().lower()
    host, port = PROVIDERS.get(provider, PROVIDERS['gmail'])
    host = os.environ.get('SMTP_HOST') or host
    try:
        port = int(os.environ.get('SMTP_PORT') or port)
    except ValueError:
        pass
    return host, port


class _MailConnection:
    """One SMTP connection per batch, never shared between requests."""

    def __init__(self):
        self.stack = ExitStack()
        self.smtp = None

    def close(self):
        self.smtp = None
        try:
            self.stack.close()
        except (OSError, smtplib.SMTPException):
            # A failed QUIT does not undo an accepted message.
            log.warning('SMTP shutdown failed')

    def send(self, message, user, password):
        if self.smtp is None:
            host, port = _smtp_target()
            tls = ssl.create_default_context()
            if port == 465:
                smtp = self.stack.enter_context(smtplib.SMTP_SSL(host, port, context=tls, timeout=20))
            else:
                smtp = self.stack.enter_context(smtplib.SMTP(host, port, timeout=20))
                smtp.starttls(context=tls)
            smtp.login(user, password)
            self.smtp = smtp
        refused = self.smtp.send_message(message)
        if refused:
            raise smtplib.SMTPRecipientsRefused(refused)


@contextmanager
def import_sender():
    """Reuse authentication while keeping every account's credentials in a separate message."""
    if not is_configured():
        yield send_email
        return
    connection = _MailConnection()
    try:
        yield partial(send_email, _batch=connection)
    finally:
        connection.close()


# --------------------------------------------------------------------------- #
# Shared e-mail theme.  EVERY message sent by send_email() is shown in this
# card (top colour bar, small label, navy title, cream body, footer, sun).
# Tables and inline styles only, because Outlook ignores most other CSS.
# New e-mails: build the body with the helpers below (or pass plain text), and
# send_email() applies the card for you; nothing else is needed.
# --------------------------------------------------------------------------- #
_CARD_MARK = '<!--fb-card-->'
_FOOTER = 'Aditya University - Faculty Feedback System'
_P_STYLE = 'margin:0 0 14px;font-size:15px;line-height:1.6;color:#4A5A72'
_SUN_CID = 'feedback-sun'


def sun_image():
    """The (content_id, bytes, mimetype) tuple for the sun watermark."""
    with open(os.path.join(os.path.dirname(__file__), 'static', 'img', 'email-sun.png'), 'rb') as f:
        return (_SUN_CID, f.read(), 'image/png')


_SELECT = 'user-select:all;-webkit-user-select:all;'


def _copy_link(values, minutes):
    from .email_copy import issue
    link = issue(values, minutes)
    if not link:
        return ''
    label = 'Copy OTP' if 'otp' in values else 'Copy employee ID or password'
    return (button(link, label) + para(f'Opens a one-time copy page for {minutes} minutes. '
                                       'Keep this link private.'))


def para(html_text):
    """One body paragraph. ``html_text`` must already be HTML-escaped."""
    return f'<p style="{_P_STYLE}">{html_text}</p>'


def button(link, label):
    from html import escape
    return ('<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
            'style="margin:22px 0"><tr><td align="center" bgcolor="#04529C" '
            'style="background:#04529C;border-radius:12px">'
            f'<a href="{escape(link)}" style="display:block;padding:13px 16px;font-size:16px;'
            f'font-weight:700;color:#FFFFFF;text-decoration:none">{escape(label)}</a>'
            '</td></tr></table>')


def code_box(code, danger=False, minutes=10):
    """The big code box. The number selects in one tap or double-click, so the phone or
    computer offers Copy straight away (mail apps cannot run a real copy button)."""
    from html import escape
    bg, fg = ('#FDECEA', '#B3261E') if danger else ('#EEF3FB', '#1558C0')
    return (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
            f'style="margin:6px 0 18px"><tr><td align="center" bgcolor="{bg}" '
            f'style="background:{bg};border-radius:12px;padding:16px 18px;font-size:32px;'
            f'font-weight:700;letter-spacing:8px;color:{fg}">'
            f'<span style="{_SELECT}">{escape(str(code))}</span></td></tr></table>'
            + _copy_link({'otp': str(code)}, minutes))


def details_box(rows, copy=False):
    """A small box of label / value rows, values lined up in one column.

    ``rows`` is a list of ``(label, value)`` or ``(label, value, True)`` (monospace value).
    With ``copy=True`` each value selects in one tap or double-click (use it only for things
    a person has to copy, such as an ID or a temporary password).
    """
    from html import escape
    label_style = 'padding-right:6px' if copy else 'white-space:nowrap'
    out = []
    for row in rows:
        label, value = row[0], row[1]
        mono = len(row) > 2 and row[2]
        face = 'font-family:Consolas,Menlo,monospace;' if mono else ''
        if copy:
            face += 'white-space:nowrap;font-size:14px;'
        out.append(f'<tr><td style="padding:3px 18px 3px 0;font-size:15px;color:#4A5A72;'
                   f'{label_style}">{escape(str(label))}</td>'
                   f'<td style="padding:3px 0;font-size:15px;font-weight:700;color:#0A1F3D;{face}">'
                   f'<span style="{_SELECT if copy else ""}">{escape(str(value))}</span></td></tr>')
    return ('<table role="presentation" cellpadding="0" cellspacing="0" style="margin:0 0 18px">'
            '<tr><td bgcolor="#EEF3FB" style="background:#EEF3FB;border-radius:12px;padding:12px 18px">'
            '<table role="presentation" cellpadding="0" cellspacing="0">' + ''.join(out)
            + '</table></td></tr></table>')


def card(title, inner, eyebrow='TL Feedback', danger=False, footer=_FOOTER):
    """Wrap ``inner`` (HTML body) in the themed card. ``title`` is plain text."""
    from html import escape
    bar = '#B3261E' if danger else '#04529C'
    heading = (f'<h1 style="margin:0 0 18px;font-size:26px;line-height:1.25;color:#0A1F3D">{escape(title)}</h1>'
               if title else '')
    return f"""{_CARD_MARK}<table role="presentation" width="100%" cellpadding="0" cellspacing="0" bgcolor="#EEF3FB" style="background:#EEF3FB"><tr><td align="center" style="padding:28px 12px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" bgcolor="#FFFFFF" style="max-width:640px;background:#FFFFFF;border:1px solid #E3E9F2;border-radius:16px;border-collapse:separate;overflow:hidden;font-family:Arial,Helvetica,sans-serif">
<tr><td height="5" bgcolor="{bar}" style="height:5px;font-size:0;line-height:0;background:{bar};background-image:linear-gradient(90deg,{bar} 55%,#F26F21)">&nbsp;</td></tr>
<tr><td bgcolor="#FFF9F4" style="padding:28px 28px 0;background:#FFF9F4">
<p style="margin:0 0 8px;font-size:12px;font-weight:700;letter-spacing:1.5px;color:#4A5A72;text-transform:uppercase">{escape(eyebrow.upper())}</p>
{heading}
{inner}
<!--staff-signature-->
</td></tr>
<tr><td bgcolor="#FFF9F4" style="background:#FFF9F4"><table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>
<td valign="top" style="padding:0 8px 24px 28px;font-size:13px;line-height:1.5;color:#6B7A90">{footer}</td>
<td width="130" valign="bottom" align="right" style="font-size:0;line-height:0"><img src="cid:{_SUN_CID}" width="130" height="130" alt="" style="display:block;border:0;border-radius:0 0 15px 0"></td>
</tr></table></td></tr></table>
</td></tr></table>"""


def text_to_inner(text):
    """Plain text -> escaped paragraphs (blank line = new paragraph, newline = <br>)."""
    from html import escape
    parts = [x.strip() for x in re.split(r'\n\s*\n', (text or '').strip()) if x.strip()]
    return ''.join(para(escape(x).replace('\n', '<br>')) for x in parts)


def notice_html(title, text, link=None, link_text='Open the portal', **kw):
    """The themed card for a plain-text message, with an optional button."""
    return card(title, text_to_inner(text) + (button(link, link_text) if link else ''), **kw)


def _card_from_text(subject, text):
    """Card for a message that was given as plain text only."""
    paras = [x for x in re.split(r'\n\s*\n', (text or '').strip()) if x.strip()]
    footer = _FOOTER
    if paras and re.fullmatch(r'-?\s*Aditya University\s*[-·—]\s*Faculty Feedback System',
                              paras[-1].strip()):
        paras.pop()
    elif paras and paras[-1].strip().lower().startswith('best wishes'):
        footer = 'Best wishes,<br>' + _FOOTER
        paras.pop()
    return card(subject or 'Faculty Feedback', text_to_inner('\n\n'.join(paras)), footer=footer)


def _adopt_legacy(subject, html):
    """Safety net: put an old-style HTML body into the card (first heading -> title)."""
    from html import escape
    title = escape(subject or 'Faculty Feedback')
    m = re.search(r'<h[1-3][^>]*>(.*?)</h[1-3]>', html, re.I | re.S)
    if m:
        t = re.sub(r'<[^>]+>', '', m.group(1)).strip()
        if t and t.lower() != 'aditya university':
            title = t
        html = html[:m.start()] + html[m.end():]
    html = re.sub(r'<p>', f'<p style="{_P_STYLE}">', html)
    html = re.sub(r'<a href=', '<a style="color:#04529C" href=', html)
    return card_raw_title(title, html)


def card_raw_title(escaped_title, inner):
    from html import unescape
    return card(unescape(escaped_title), inner)



def send_dean_email(to, subject, text, html):
    """Only Dean-initiated staff mail opts in. Never sign OTP or Admin messages."""
    from .security import current_user
    from . import dean_signature
    actor = current_user()
    if not actor or actor['role'] != 'dean':
        return send_email(to, subject, text, html=html)
    try:
        plain, block, images = dean_signature.signature(actor)
    except Exception:
        log.exception('Could not render Dean contact image')
        return send_email(to, subject, text, html=html)
    if _CARD_MARK not in html:
        html = _adopt_legacy(subject, html)
    html = html.replace('<!--staff-signature-->', block, 1)
    return send_email(to, subject, text + '\n\n' + plain, html=html, inline_images=images)


def mail_day_key(now=None):
    """Label of the current quota window (9 AM to 9 AM, India time), e.g. '2026-12-28'."""
    current = (now or datetime.now(_IST)).astimezone(_IST)
    return (current - timedelta(hours=MAIL_RESET_HOUR)).date().isoformat()


def mail_sent_today(now=None):
    """How many mails the current window has sent so far."""
    from . import db
    row = db.query('SELECT sent FROM mail_quota WHERE day=?', (mail_day_key(now),), one=True)
    return int(row['sent']) if row else 0


def _reserve_mail_slot():
    """Count one outgoing mail. Returns the window label, or None when the day's limit is used up."""
    from . import db
    day = mail_day_key()
    db.execute('INSERT INTO mail_quota(day, sent) VALUES(?, 0) ON CONFLICT(day) DO NOTHING', (day,))
    cur = db.execute('UPDATE mail_quota SET sent = sent + 1 WHERE day=? AND sent < ?',
                     (day, MAIL_DAILY_LIMIT))
    return day if cur.rowcount == 1 else None


def _release_mail_slot(day):
    """Give back a counted slot when the send failed, so failures do not use up the quota."""
    from . import db
    db.execute('UPDATE mail_quota SET sent = sent - 1 WHERE day=? AND sent > 0', (day,))


def send_email(to, subject, text, html=None, attachments=None, inline_images=None, *, _batch=None):
    """Send one message. Returns True on success, False otherwise (never raises).

    ``attachments`` is an optional list of ``(filename, bytes, mimetype)``,
    e.g. ``('pending.pdf', pdf_bytes, 'application/pdf')``.
    ``inline_images`` is an optional list of ``(content_id, bytes, mimetype)``
    related to the HTML body.
    """
    _failure.reason = ''
    recipient = clean_email(to)
    if not recipient:
        log.warning('Refusing to send mail: invalid recipient address %r', to)
        _failure.reason = 'the recipient address is not valid'
        return False
    subject = ' '.join(str(subject or '').split())      # no header injection
    if not html:
        if inline_images:
            log.error('Refusing to send inline images without an HTML e-mail body.')
            return False
        html = _card_from_text(subject, text)
    elif _CARD_MARK not in html:
        html = _adopt_legacy(subject, html)
    if f'cid:{_SUN_CID}' in html and not any(i[0] == _SUN_CID for i in (inline_images or [])):
        inline_images = list(inline_images or []) + [sun_image()]
    user = os.environ.get('MAIL_USER')
    password = (os.environ.get('MAIL_APP_PASSWORD') or '').replace(' ', '')
    if not (user and password):
        if os.environ.get('VERCEL'):
            log.error('Mail is not configured (MAIL_USER / MAIL_APP_PASSWORD).')
            _failure.reason = 'mail is not set up on the server (MAIL_USER / MAIL_APP_PASSWORD)'
            return False
        names = ', '.join(a[0] for a in (attachments or [])) or 'none'
        print('\n' + '=' * 60 + '\n[DEV MAIL - no MAIL_USER configured]\n'
              f'To: {recipient}\nSubject: {subject}\nAttachments: {names}\n\n{text}\n'
              + '=' * 60 + '\n', flush=True)
        return True

    msg = EmailMessage()
    msg['Date'] = formatdate(localtime=False, usegmt=True)
    msg['Message-ID'] = make_msgid(domain=user.rsplit('@', 1)[-1])
    msg['Subject'] = subject
    msg['From'] = f"{os.environ.get('MAIL_FROM_NAME', 'Aditya University Feedback')} <{user}>"
    msg['To'] = recipient
    msg.set_content(text)
    if html:
        msg.add_alternative(html, subtype='html')
    if inline_images:
        html_part = msg.get_body(preferencelist=('html',))
        if html_part is None:
            log.error('Refusing to send inline images without an HTML e-mail body.')
            return False
        for content_id, data, mimetype in inline_images:
            maintype, _, subtype = (mimetype or 'application/octet-stream').partition('/')
            html_part.add_related(data, maintype=maintype,
                                  subtype=subtype or 'octet-stream',
                                  cid=f'<{content_id}>')
    for filename, data, mimetype in (attachments or []):
        maintype, _, subtype = (mimetype or 'application/octet-stream').partition('/')
        msg.add_attachment(data, maintype=maintype, subtype=subtype or 'octet-stream',
                           filename=filename)
    slot_day = None
    if has_app_context():
        slot_day = _reserve_mail_slot()
        if slot_day is None:
            _failure.reason = (f'the daily e-mail limit of {MAIL_DAILY_LIMIT} is used up; '
                               'sending resumes at 9 AM')
            log.warning('Daily e-mail limit of %s reached; message not sent', MAIL_DAILY_LIMIT)
            return False
    connection = _batch or _MailConnection()
    try:
        try:
            connection.send(msg, user, password)
        except Exception as first:
            if _batch or not _transient(first):
                raise
            # A dropped or timed-out connection often works on a fresh one.
            connection.close()
            connection = _MailConnection()
            connection.send(msg, user, password)
        if _batch:
            log.info('Account email accepted by SMTP, message_id=%s', msg['Message-ID'])
        return True
    except Exception as exc:
        connection.close()
        if slot_day:
            _release_mail_slot(slot_day)
        code = getattr(exc, 'smtp_code', None)
        if isinstance(exc, smtplib.SMTPRecipientsRefused):
            code = next(iter(exc.recipients.values()), (None,))[0]
        _failure.reason = _failure_reason(exc)
        # SMTP error text can contain addresses or credentials. Log only safe metadata.
        log.warning('SMTP failure type=%s code=%s message_id=%s',
                    type(exc).__name__, code, msg['Message-ID'])
        return False
    finally:
        if not _batch:
            connection.close()


def code_email(code, purpose, minutes):
    """Return (subject, text, html) for a verification / reset code."""
    if purpose == 'reset_password':
        subject = 'Your password reset code'
        lead = 'Use this code to reset your Faculty Feedback password:'
    elif purpose in ('admin_lost_1', 'admin_lost_2'):
        subject = 'Administrator authenticator recovery code'
        lead = ('Someone asked to remove the authenticator on the administrator account. '
                'Use this code only if it was you:')
    elif purpose == 'lost_device':
        subject = 'Authenticator recovery code'
        lead = ('Someone asked to remove the authenticator app on your feedback account '
                '(no phone, no backup codes). Use this code only if it was you:')
    elif purpose == 'setup_authenticator':
        subject = 'Set up your authenticator app'
        lead = 'Use this code to set up the authenticator app for your feedback account:'
    elif purpose == 'change_email_old':
        subject = 'Approve the change of your email address'
        lead = ('Someone asked to change the email on your feedback account. '
                'Use this code only if it was you:')
    elif purpose == 'change_email_new':
        subject = 'Confirm your new email address'
        lead = 'Use this code to confirm this as the new email for your feedback account:'
    elif purpose == 'student_complaint':
        subject = 'Your college issue reporting code'
        lead = 'Use this code to submit your college issue report:'
    elif purpose == 'student_feedback':
        subject = 'Your feedback verification code'
        lead = 'Use this code to open protected feedback in your current session:'
    elif purpose == 'student_login':
        subject = 'Your sign-in code'
        lead = 'Use this code to sign in to the Faculty Feedback portal:'
    else:
        subject = 'Confirm your email address'
        lead = 'Use this code to confirm your email address:'
    text = (f'{lead}\n\n    {code}\n\nThe code expires in {minutes} minutes. '
            'If you did not ask for it, you can ignore this email.\n\n'
            '— Aditya University · Faculty Feedback System')
    from html import escape
    html = card(subject, para(escape(lead)) + code_box(code, minutes=minutes)
                + para(f'Press and hold or double-click the code, then choose Copy. Expires in {minutes} minutes. '
                     'If you did not ask for this, ignore this email.')
                .replace('font-size:15px', 'font-size:13px').replace('#4A5A72', '#6B7A90'))
    return subject, text, html


def credentials_email(role, emp_id, name, temp_password, login_url):
    """Return (subject, text, html) with a new HOD/Dean account's first login."""
    from html import escape
    label = 'Dean' if role == 'dean' else 'HOD'
    subject = f'Your {label} account - Aditya University Faculty Feedback'
    text = (f'Hello {name},\n\nYour {label} account on the Faculty Feedback Portal is ready.\n\n'
            f'    Employee ID:        {emp_id}\n'
            f'    Temporary password: {temp_password}\n'
            f'    Sign in at:         {login_url}\n\n'
            'You will be asked to change this password the first time you sign in. '
            'Do not share it with anyone.\n\n'
            '- Aditya University - Faculty Feedback System')
    html = card(subject,
                para(f'Hello {escape(name)},')
                + para(f'Your <b style="color:#0A1F3D">{label}</b> account on the Faculty Feedback Portal is ready.')
                + details_box([('Employee ID', emp_id), ('Temporary password', temp_password, True)],
                            copy=True)
                + _copy_link({'employee': str(emp_id), 'password': temp_password}, 10)
                + para('Press and hold or double-click the Employee ID or temporary password, then choose Copy.')
                .replace('font-size:15px', 'font-size:13px').replace('#4A5A72', '#6B7A90')
                + button(login_url, 'Sign in here')
                + para('You must change this password at your first sign in. '
                       'Do not share it with anyone.'))
    return subject, text, html


def delete_code_email(code, role, emp_id, name, requested_by, minutes):
    """Return (subject, text, html) for the HOD/Dean permanent-delete confirmation."""
    from html import escape
    label = 'Dean' if role == 'dean' else 'HOD'
    subject = f'Confirm permanent deletion of {label} {emp_id}'
    text = (f'An administrator ({requested_by}) asked to PERMANENTLY DELETE this account:\n\n'
            f'    {label}: {name} ({emp_id})\n\n'
            f'Confirmation code:\n\n    {code}\n\n'
            f'The code expires in {minutes} minutes. If you did not expect this, do not share '
            'the code - the account will not be deleted.\n\n'
            '- Aditya University - Faculty Feedback System')
    html = card('Confirm account deletion',
                para(f'An administrator (<b style="color:#0A1F3D">{escape(requested_by)}</b>) asked to '
                     f'<b style="color:#0A1F3D">permanently delete</b> this account:')
                + para(f'<b style="color:#0A1F3D">{label}: {escape(name)} ({escape(emp_id)})</b>')
                + code_box(code, danger=True, minutes=minutes)
                + para(f'Expires in {minutes} minutes. If you did not expect this, do not share the code.'),
                danger=True)
    return subject, text, html


def delete_forms_code_email(code, count, requested_by, minutes, *, dean_form=None):
    """Return (subject, text, html) for feedback-form deletion confirmation."""
    from html import escape
    actor = 'You (Dean)' if dean_form else 'An administrator'
    # Name only the department and phase; the full list is on the confirmation page.
    groups = list(dict.fromkeys(' / '.join(f.split(' / ')[:2]) for f in dean_form.split(' | '))) if dean_form else []
    more = f' and {len(groups) - 3} more' if len(groups) > 3 else ''
    summary = ', '.join(groups[:3]) + more
    form_text = f'Forms: {summary}\n\n' if summary else ''
    form_html = para(f'Forms: {escape(summary)}') if summary else ''
    subject = f'Confirm deletion of {count} feedback form(s)'
    text = (f'{actor} ({requested_by}) asked to SOFT-DELETE {count} feedback form(s).\n\n'
            f'{form_text}'
            f'Confirmation code:\n\n    {code}\n\n'
            f'The code expires in {minutes} minutes. If you did not expect this, do not share '
            'the code - the forms will not be deleted.\n\n'
            '- Aditya University - Faculty Feedback System')
    html = card('Confirm feedback-form deletion',
                para(f'{actor} (<b style="color:#0A1F3D">{escape(requested_by)}</b>) asked to '
                     f'<b style="color:#0A1F3D">soft-delete {count} feedback form(s)</b>.')
                + form_html
                + code_box(code, danger=True, minutes=minutes)
                + para(f'Expires in {minutes} minutes. If you did not expect this, do not share the code.'),
                danger=True)
    return subject, text, html


def delete_import_code_email(code, semester, academic_year, filenames, requested_by, minutes):
    """Return (subject, text, html) for deleting a semester's imported timetable data."""
    from html import escape
    subject = f'Confirm deletion of imported timetable data - Semester {semester}, {academic_year}'
    files = ', '.join(filenames) or 'imported timetable'
    text = (f'An administrator ({requested_by}) asked to PERMANENTLY DELETE the imported '
            f'timetable data for Semester {semester}, {academic_year} (files: {files}).\n\n'
            'This removes the timetables, class sessions and student/teacher records that '
            'were created by the import. It cannot be undone.\n\n'
            f'Confirmation code:\n\n    {code}\n\n'
            f'The code expires in {minutes} minutes. If you did not expect this, do not share '
            'the code - nothing will be deleted.\n\n'
            '- Aditya University - Faculty Feedback System')
    html = card('Confirm timetable import deletion',
                para(f'An administrator (<b style="color:#0A1F3D">{escape(requested_by)}</b>) asked to '
                     f'<b style="color:#0A1F3D">permanently delete</b> the imported timetable data for '
                     f'<b style="color:#0A1F3D">Semester {semester}, {escape(academic_year)}</b>.')
                + para(f'Files: {escape(files)}')
                + code_box(code, danger=True, minutes=minutes)
                + para(f'Expires in {minutes} minutes. If you did not expect this, do not share the code.'),
                danger=True)
    return subject, text, html


def account_removed_email(role, name, emp_id):
    """Return (subject, text, html) telling a HOD/Dean their account was removed."""
    from html import escape
    label = 'Dean' if role == 'dean' else 'HOD'
    subject = f'Your {label} account has been removed - thank you for your contribution'
    text = (f'Dear {name},\n\n'
            f'Your {label} account (Employee ID: {emp_id}) on the Aditya University '
            'Faculty Feedback Portal has been removed by the administrator.\n\n'
            'Thank you for your contribution and support to the Faculty Feedback System. '
            'We truly appreciate the time and effort you gave.\n\n'
            'If you believe this was done by mistake, please contact the administrator.\n\n'
            'Best wishes,\nAditya University - Faculty Feedback System')
    html = card(f'Your {label} account has been removed',
                para(f'Dear {escape(name)},')
                + para(f'Your <b style="color:#0A1F3D">{label}</b> account (Employee ID: '
                       f'<b style="color:#0A1F3D">{escape(str(emp_id))}</b>) on the Faculty Feedback '
                       'Portal has been removed by the administrator.')
                + para('Thank you for your contribution and support to the Faculty Feedback System. '
                       'We truly appreciate the time and effort you gave.')
                + para('If you believe this was done by mistake, please contact the administrator.'),
                footer='Best wishes,<br>' + _FOOTER)
    return subject, text, html


def authenticator_notice(to, name, action):
    """Tell a user their authenticator app was set up, changed, or reset.

    The message never contains a secret, a setup key or a code. Returns True only if
    the mail was accepted for sending.
    """
    if not to:
        return False
    when = datetime.utcnow().strftime('%d %b %Y, %H:%M UTC')
    hello = f"Hello {name or 'student'},"
    if action == 'added':
        subject = 'An authenticator app was set up on your feedback account'
        body = f'An authenticator app was set up for your feedback account on {when}.'
    elif action == 'replaced':
        subject = 'The authenticator app on your feedback account was changed'
        body = (f'The authenticator app on your feedback account was changed on {when}. '
                'Set up your new authenticator before using protected feedback forms.')
    else:
        subject = 'The authenticator app on your feedback account was reset'
        body = (f'The authenticator app on your feedback account was reset by the administrator on '
                f'{when}. You will set up a new one at your next login.')
    text = (f'{hello}\n\n{body}\n\n'
            'If this was not you, contact the administrator straight away.\n')
    return bool(send_email(to, subject, text))


_SECURITY_EVENTS = {
    'password_reset': ('Your feedback account password was changed',
                       'The password for your feedback account was changed on {when} using '
                       'your authenticator app.'),
    'backup_code_used': ('A backup code was used on your feedback account',
                         'A backup code was used on your feedback account on {when}. Your '
                         'authenticator app is still set up, and you have fewer backup codes '
                         'left.'),
    'lost_device_reset': ('Your authenticator was removed after a lost-device recovery',
                          'A lost-device recovery was completed on your feedback account on '
                          '{when}. The old authenticator and all remaining backup codes were '
                          'removed, and you will set up a new authenticator at your next '
                          'sign-in.'),
    'lost_device_reset_mailbox': ('Your authenticator was removed using an emailed code',
                                  'The authenticator app and all backup codes on your feedback '
                                  'account were removed on {when} using a code sent to this '
                                  'email, and the password was changed. You will set up a new '
                                  'authenticator at your next sign-in.'),
    'lost_device_reset_signin': ('Your authenticator was removed after a Microsoft/Google sign-in',
                                 'The authenticator app and all backup codes on your feedback '
                                 'account were removed on {when} after you confirmed your email '
                                 'with a Microsoft or Google sign-in, and the password was '
                                 'changed. You will set up a new authenticator at your next '
                                 'sign-in.'),
    'backup_codes_regenerated': ('New backup codes were created for your feedback account',
                                 'A new set of backup codes was created for your feedback '
                                 'account on {when}. Your older codes no longer work.'),
    'authenticator_reset': ('The authenticator on your feedback account was reset',
                            'The authenticator app on your feedback account was reset by an '
                            'administrator on {when}. You will set up a new one at your next '
                            'sign-in.'),
}


def security_notice(to, name, event):
    """Notify an account holder of a security event (any role). Notification only.

    ``event`` is one of ``password_reset``, ``backup_code_used`` (authenticator stays),
    ``lost_device_reset`` (authenticator removed), ``backup_codes_regenerated`` or
    ``authenticator_reset`` (administrator reset).  The message never contains a
    password, secret, setup key, link or code.  Returns True only if the mail was accepted
    for sending; an unknown event or empty address returns False and sends nothing.
    """
    if not to or event not in _SECURITY_EVENTS:
        return False
    subject, body = _SECURITY_EVENTS[event]
    when = datetime.utcnow().strftime('%d %b %Y, %H:%M UTC')
    text = (f"Hello {name or 'there'},\n\n{body.format(when=when)}\n\n"
            'If this was not you, contact the administrator straight away.\n\n'
            '- Aditya University - Faculty Feedback System\n')
    return bool(send_email(to, subject, text))



def pending_feedback_email(name, link, deadlines=()):
    """Return the send_email arguments reminding a student to submit pending feedback:
    (subject, text, html, attachments, inline_images).

    The HTML follows the student login card. It uses tables and inline styles
    because Outlook ignores most other CSS.
    """
    from html import escape
    name = name or 'Student'
    deadline_lines = []
    deadline_box = ''
    if deadlines:
        label = 'Feedback deadline' if len(deadlines) == 1 else 'Feedback deadlines'
        heading = f'{label} (college time)'
        deadline_lines.append(heading + '\n' + '\n'.join(deadlines))
        deadline_box = callout(escape(heading) + '<br><strong>'
                               + '<br>'.join(escape(d) for d in deadlines) + '</strong>')
    text, _ = _portal_mail(name, [
        'Our records show that you have not submitted your faculty feedback yet.',
        *deadline_lines,
        'Please sign in to the Faculty Feedback Portal and complete it before the deadline.',
        'Please give your honest review of your teachers. Your name is completely hidden, '
        'so your teachers will not know who wrote the feedback.',
        'If you have already submitted it, you can ignore this e-mail.'], link)
    b = 'style="color:#0A1F3D"'
    html = card('Your feedback is pending',
                para(f'Dear {escape(name)},')
                + para('Our records show that you have not submitted your faculty feedback yet.')
                + deadline_box
                + para('Please sign in to the Faculty Feedback Portal and complete it before the deadline.')
                + para(f'Please give your honest review of your teachers. Your responses are <b {b}>anonymous</b> '
                       '&#8212; your name is completely hidden, so your teachers will not know who wrote the feedback.')
                + button(link, 'Give feedback')
                + para('If you have already submitted it, you can ignore this e-mail.')
                .replace('font-size:15px', 'font-size:13px').replace('#4A5A72', '#6B7A90'),
                eyebrow='Feedback reminder', footer='Best wishes,<br>' + _FOOTER)
    return ('Reminder: please submit your faculty feedback', text, html, None,
            [sun_image()])


def callout(html_text):
    """A full-width light-blue rounded box for one highlighted line (``html_text`` must
    already be HTML-escaped)."""
    return ('<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
            'style="margin:0 0 16px"><tr><td bgcolor="#EEF3FB" style="background:#EEF3FB;'
            'border-radius:12px;padding:14px 20px;font-size:15px;line-height:1.5;'
            f'color:#4A5A72">{html_text}</td></tr></table>')


def forms_opened_email(roll, semester, deadline, link):
    """Return the send_email arguments telling a student that the feedback forms of a semester
    are now open: (subject, text, html, attachments, inline_images).

    The mail deliberately does not say who opened the forms.  The greeting uses the student's ROLL NUMBER, never the name.  ``semester`` is a label such
    as ``'Semester 5'`` (empty when unknown) and ``deadline`` a ready-made date such as
    ``'30 Dec 2026'`` (empty when the forms have none).  Everything is HTML-escaped.
    """
    from html import escape
    roll = (roll or '').strip().upper() or 'Student'
    semester = (semester or '').strip()
    which = semester or 'your current semester'
    subject = f'Your feedback forms are now open - {semester}' if semester \
        else 'Your feedback forms are now open'
    opened = f'Your feedback forms for {which} are now open.'
    ask = ('Please take a few minutes to give your feedback, and please make it genuine and '
           'honest. Your real opinion is what helps your teachers teach better and helps the '
           'college improve for you and the students after you.')
    anon = ('Your answers are anonymous: your name is completely hidden, so your teachers will '
            'not know who wrote the feedback.')
    ignore = 'If you have already submitted it, you can ignore this e-mail.'

    text = f'Dear {roll},\n\n{opened}\n\n{ask}\n\n'
    if deadline:
        text += f'Please submit before {deadline}.\n\n'
    text += f'{anon}\n\nGive feedback: {link}\n\n{ignore}\n\nBest wishes,\n{_FOOTER}\n'

    b = 'style="color:#0A1F3D"'
    html = card('Your feedback matters',
                para(f'Dear {escape(roll)},')
                + para(f'Your feedback forms for <b {b}>{escape(which)}</b> are now open.')
                + para('Please take a few minutes to give your feedback, and please make it '
                       f'<b {b}>genuine and honest</b>. Your real opinion is what helps your '
                       'teachers teach better and helps the college improve for you and the '
                       'students after you.')
                + (callout(f'Please submit before <b {b}>{escape(deadline)}</b>.')
                   if deadline else '')
                + para(f'Your answers are <b {b}>anonymous</b>: your name is completely hidden, '
                       'so your teachers will not know who wrote the feedback.')
                + button(link, 'Give feedback')
                + para(ignore).replace('font-size:15px', 'font-size:13px')
                .replace('#4A5A72', '#6B7A90'),
                footer='Best wishes,<br>' + _FOOTER)
    return subject, text, html, None, [sun_image()]


def _stamp():
    return datetime.utcnow().strftime('%d %b %Y, %H:%M UTC')


def _portal_mail(recipient, paragraphs, link=None, link_text='Open the portal', title=None):
    """Shared (text, html) body for the short portal notices below.

    ``paragraphs`` is a list of plain strings.  Everything is HTML-escaped in the HTML
    part, so a reason typed by a user can never inject markup into a message.
    """
    from html import escape
    text = f'Dear {recipient},\n\n' + '\n\n'.join(paragraphs)
    if link:
        text += f'\n\n{link_text}: {link}'
    text += '\n\nBest wishes,\nAditya University - Faculty Feedback System\n'
    html = card(title or 'Faculty Feedback portal',
                para(f'Dear {escape(recipient)},') + ''.join(para(escape(p)) for p in paragraphs)
                + (button(link, link_text) if link else ''),
                footer='Best wishes,<br>' + _FOOTER)
    return text, html


def _actor_phrase(actor_name, actor_role):
    role = 'Administrator' if actor_role == 'admin' else 'HOD'
    return f'{actor_name} ({role})' if actor_name else f'the {role}'


def semester_status_email(recipient, labels, action, actor_name, actor_role, link=None,
                          reason=None):
    """Return (subject, text, html) telling a HOD that semester(s) of theirs changed.

    ``recipient`` is the HOD being written to; ``actor_name`` / ``actor_role`` (``hod`` or
    ``admin``) say who made the change.  ``action`` is ``archived`` or ``restored``
    (unarchived).  ``labels`` are term labels such as ``'Semester 5, 2026-27, ECE'``.
    """
    labels = list(labels)
    one = len(labels) == 1
    what = labels[0] if one else f'{len(labels)} semesters'
    who = _actor_phrase(actor_name, actor_role)
    listing = '' if one else ' Semesters: ' + '; '.join(labels) + '.'
    if action == 'archived':
        subject = (f'Semester archived - {labels[0]}' if one
                   else f'{len(labels)} semesters archived')
        paras = [f'{what} was archived by {who} on {_stamp()}.{listing}',
                 'It is now read-only: its feedback can no longer be opened, created or '
                 'answered. All feedback, reports and history are kept.',
                 'Only the Administrator can unarchive a semester. If it must be reopened, '
                 'send an unarchive request (a reason is optional) from the Import and '
                 'Archive page.']
    else:
        subject = (f'Semester unarchived - {labels[0]}' if one
                   else f'{len(labels)} semesters unarchived')
        paras = [f'{what} was unarchived by {who} on {_stamp()}.{listing}',
                 'It is active again, so feedback can be opened for it.']
        if reason:
            paras.append(f'Reason recorded: {reason}')
    text, html = _portal_mail(recipient or 'HOD', paras, link, 'Open Import and Archive',
                              title=subject)
    return subject, text, html


def unarchive_decision_email(recipient, label, approved, admin_name, note=None, link=None):
    """Return (subject, text, html) telling a HOD how the Administrator ruled on their
    request to unarchive ``label``.  ``note`` is the Administrator's optional comment."""
    who = _actor_phrase(admin_name, 'admin')
    if approved:
        subject = f'Unarchive request approved - {label}'
        paras = [f'Your request to unarchive {label} was approved by {who} on {_stamp()}.',
                 'The semester is active again, so feedback can be opened for it.']
    else:
        subject = f'Unarchive request rejected - {label}'
        paras = [f'Your request to unarchive {label} was rejected by {who} on {_stamp()}.',
                 'The semester stays archived and read-only. You can send a new request '
                 'from the Import and Archive page if circumstances change.']
    if note:
        paras.append(f'Administrator comment: {note}')
    text, html = _portal_mail(recipient or 'HOD', paras, link, 'Open Import and Archive',
                              title=subject)
    return subject, text, html


def unarchive_request_sent_email(recipient, labels, reason=None, link=None):
    """Return (subject, text, html) confirming to a HOD that their request was sent."""
    labels = list(labels)
    what = labels[0] if len(labels) == 1 else f'{len(labels)} semesters'
    subject = f'Unarchive request sent successfully - {what}'
    paras = [f'Your request to unarchive {what} was sent successfully to the Administrator '
             f'on {_stamp()}.', 'Semesters: ' + '; '.join(labels) + '.']
    if reason:
        paras.append(f'Your reason: {reason}')
    paras.append('You will receive another e-mail when each request is approved or rejected.')
    text, html = _portal_mail(recipient or 'HOD', paras, link, 'Open Import and Archive',
                              title=subject)
    return subject, text, html


def unarchive_request_received_email(recipient, hod_name, labels, reason=None, link=None):
    """Return (subject, text, html) telling the Administrator a HOD sent a request."""
    labels = list(labels)
    what = labels[0] if len(labels) == 1 else f'{len(labels)} semesters'
    subject = f'Unarchive request from {hod_name} - {what}'
    paras = [f'{hod_name} (HOD) asked you to unarchive {what} on {_stamp()}.',
             'Semesters: ' + '; '.join(labels) + '.']
    if reason:
        paras.append(f'Reason: {reason}')
    paras.append('Please sign in to approve or reject the request.')
    text, html = _portal_mail(recipient or 'Administrator', paras, link,
                              'Review unarchive requests', title=subject)
    return subject, text, html
