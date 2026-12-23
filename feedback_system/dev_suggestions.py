"""Suggestions to the developers (HOD, Dean, Admin) and the private developer inbox.

The inbox at /dev-desk1774 is linked from nowhere and has its own password
(DEV_PANEL_PASSWORD, at least 12 characters). Without it the page is a 404.
"""
import hashlib
import hmac
import io
import os
import time

from flask import (Blueprint, Response, abort, current_app, flash, redirect,
                   render_template, request, session, url_for)

from . import db, mailer
from .security import (audit, current_user, register_login_failure,
                       login_locked, role_required)

bp = Blueprint('dev_suggestions', __name__)

MAX_TEXT = 3000
MAX_IMAGES = 10
MAX_IMAGE_BYTES = 1300 * 1024      # the browser shrinks photos further before upload
MAX_PER_HOUR = 5
SESSION_SECONDS = 2 * 3600


def _clean_image(raw):
    """Re-encode an upload as JPEG (drops metadata). None if it is not a JPG/PNG."""
    from PIL import Image, ImageOps
    try:
        img = Image.open(io.BytesIO(raw))
        if img.format not in ('JPEG', 'PNG') or img.width * img.height > 25_000_000:
            return None
        img = ImageOps.exif_transpose(img)
        img.thumbnail((1600, 1600))
        if img.mode != 'RGB':
            rgba = img.convert('RGBA')
            img = Image.new('RGB', rgba.size, 'white')
            img.paste(rgba, mask=rgba.getchannel('A'))
        out = io.BytesIO()
        img.save(out, 'JPEG', quality=85, optimize=True)
        return out.getvalue()
    except Exception:
        return None


def _developer_emails():
    return [e for e in (mailer.clean_email(x) for x in
                        os.environ.get('DEVELOPER_EMAILS', '').split(',')) if e]


@bp.route('/suggestions', methods=['POST'])
@role_required('hod', 'dean', 'admin')
def submit():
    user = current_user()
    back = redirect(url_for('photos.profile'))
    text = (request.form.get('message') or '').strip()
    files = [f for f in request.files.getlist('images') if f and f.filename]
    if not text or len(text) > MAX_TEXT:
        flash(f'Please write a suggestion of up to {MAX_TEXT} characters.', 'error')
        return back
    if len(files) > MAX_IMAGES:
        flash(f'You can attach up to {MAX_IMAGES} photos.', 'error')
        return back
    images = []
    for f in files:
        raw = f.read(MAX_IMAGE_BYTES + 1)
        data = _clean_image(raw) if len(raw) <= MAX_IMAGE_BYTES else None
        if data is None:
            flash('Each image must be a JPG or PNG of at most 1.3 MB.', 'error')
            return back
        images.append(data)
    now = int(time.time())
    recent = db.query('SELECT COUNT(*) AS n FROM dev_suggestions WHERE user_id=? AND created_ts>?',
                      (user['id'], now - 3600), one=True)['n']
    if recent >= MAX_PER_HOUR:
        flash('You have sent several suggestions recently. Please try again later.', 'error')
        return back

    conn = db.get_db()
    sid = db.insert_id(
        'INSERT INTO dev_suggestions(user_id, name, role, email, message, created_ts) '
        'VALUES(?,?,?,?,?,?)',
        (user['id'], user['name'], user['role'], user.get('email') or '', text, now))
    for data in images:
        conn.execute('INSERT INTO dev_suggestion_images(suggestion_id, data) VALUES(?,?)',
                     (sid, data))
    conn.commit()
    audit('dev_suggestion.create', 'dev_suggestion', sid)

    # The suggestion is already saved, so a mail failure never loses it.
    role = {'hod': 'HOD', 'dean': 'Dean', 'admin': 'Admin'}[user['role']]
    attachments = [(f'suggestion-{sid}-{i}.jpg', d, 'image/jpeg') for i, d in enumerate(images, 1)]
    recipients = _developer_emails()
    if not recipients:
        current_app.logger.warning('DEVELOPER_EMAILS is not set; no developer mail sent.')
    for to in recipients:
        mailer.send_email(
            to, f'New suggestion #{sid} from {role} {user["name"]}',
            f'{user["name"]} ({role}, {user.get("email") or "no email"}) wrote:\n\n{text}',
            attachments=attachments)
    if user.get('email'):
        mailer.send_email(
            user['email'], 'Thank you for your suggestion',
            f'Dear {user["name"]},\n\nThank you for your suggestion. We have received it '
            'and we will look into it.\n\nThe developers')
    flash('Thank you! Your suggestion was sent. We will look into it.', 'success')
    return back


# --- private developer inbox ----------------------------------------------- #
def _password():
    value = os.environ.get('DEV_PANEL_PASSWORD', '')
    if len(value) < 12:
        abort(404)
    return value


def _stamp(password):
    return hmac.new(current_app.config['SECRET_KEY'].encode(), password.encode(),
                    hashlib.sha256).hexdigest()


def _signed_in():
    stamp = _stamp(_password())
    data = session.get('dev_desk') or {}
    return (hmac.compare_digest(data.get('stamp', ''), stamp)
            and time.time() - data.get('at', 0) < SESSION_SECONDS)


@bp.after_request
def _private(resp):
    if request.path.startswith('/dev-desk1774'):
        resp.headers['Cache-Control'] = 'no-store'
        resp.headers['X-Robots-Tag'] = 'noindex, nofollow'
    return resp


@bp.route('/dev-desk1774', methods=['GET', 'POST'])
def desk():
    password = _password()
    error = None
    if request.method == 'POST':
        key = f'devdesk:{request.remote_addr}'
        if login_locked(key):
            error = 'Too many attempts. Try again later.'
        elif hmac.compare_digest((request.form.get('password') or '').encode(), password.encode()):
            session['dev_desk'] = {'stamp': _stamp(password), 'at': time.time()}
            return redirect(url_for('dev_suggestions.desk'))
        else:
            register_login_failure(key, 5, 900)
            error = 'Wrong password.'
    if not _signed_in():
        return render_template('dev_desk.html', signed_in=False, error=error)
    rows = [dict(r) for r in db.query(
        'SELECT * FROM dev_suggestions ORDER BY id DESC LIMIT 200')]
    images = {}
    for r in db.query('SELECT id, suggestion_id FROM dev_suggestion_images ORDER BY id'):
        images.setdefault(r['suggestion_id'], []).append(r['id'])
    for r in rows:
        r['images'] = images.get(r['id'], [])
        r['when'] = time.strftime('%d %b %Y, %I:%M %p IST', time.gmtime(r['created_ts'] + 19800))
    return render_template('dev_desk.html', signed_in=True, rows=rows)


@bp.route('/dev-desk1774/image/<int:image_id>')
def image(image_id):
    if not _signed_in():
        abort(404)
    row = db.query('SELECT data FROM dev_suggestion_images WHERE id=?', (image_id,), one=True)
    if not row:
        abort(404)
    return Response(bytes(row['data']), mimetype='image/jpeg')


@bp.route('/dev-desk1774/logout', methods=['POST'])
def logout():
    session.pop('dev_desk', None)
    return redirect(url_for('dev_suggestions.desk'))
