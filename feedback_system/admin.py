"""Admin area: dashboard, academic data, form builder, tracking, results."""
import hashlib
import os
import json
from collections import Counter
from datetime import datetime

from flask import (Blueprint, abort, current_app, flash, jsonify, redirect,
                   render_template, request, session, url_for, Response)

from . import authenticator, category_forms, complaints, db, mailer, services, verification
from . import semester_lifecycle as lifecycle
from . import unarchive_requests
from .email_copy import email_url
from .feedback_categories import ScopeError
from .security import (current_user, hash_password, role_required, audit,
                       scoped_branches)

bp = Blueprint('admin', __name__, url_prefix='/admin')


def admin_only(view):
    return role_required('admin')(view)


def admin_or_dean(view):
    """University-wide tools a Dean may also use: shared question sets and the semester archive."""
    return role_required('admin', 'dean')(view)


@bp.get('/student-emails')
@admin_only
def student_emails():
    pairs = mailer.mail_pairs()
    counts = mailer.students_per_term()
    groups = {}
    for r in db.query("""SELECT DISTINCT t.branch_id AS branch_id, b.code AS code,
                                t.semester_id AS semester_id, s.number AS number, s.label AS label
                         FROM timetables t
                         JOIN branches b ON b.id=t.branch_id
                         JOIN semesters s ON s.id=t.semester_id
                         WHERE t.is_deleted=0
                         ORDER BY b.code, s.number"""):
        key = (r['branch_id'], r['semester_id'])
        group = groups.setdefault(r['branch_id'], {'id': r['branch_id'], 'code': r['code'], 'terms': []})
        group['terms'].append({'semester_id': r['semester_id'], 'number': r['number'],
                               'label': r['label'], 'students': counts.get(key, 0),
                               'allowed': pairs is None or key in pairs})
    for group in groups.values():
        group['all_on'] = all(t['allowed'] for t in group['terms'])
        group['allowed_students'] = sum(t['students'] for t in group['terms'] if t['allowed'])
    return render_template('admin_student_mails.html', groups=list(groups.values()),
                           mails_sent_today=mailer.mail_sent_today(),
                           mail_daily_limit=mailer.MAIL_DAILY_LIMIT)


@bp.post('/student-mails')
@admin_only
def update_student_mails():
    value = request.form.get('enabled')
    if value not in ('0', '1'):
        abort(400)
    db.execute('INSERT INTO mail_settings(id, student_mails) VALUES(1, ?) '
               'ON CONFLICT(id) DO UPDATE SET student_mails=excluded.student_mails', (int(value),))
    state = 'on' if value == '1' else 'off'
    audit('admin.student_mails', 'mail_settings', 1, state)
    flash(f'Student e-mails are now {state}.', 'success')
    return redirect(url_for('admin.student_emails'))


@bp.post('/student-mail-departments')
@admin_only
def update_student_mail_departments():
    """Save the chosen (department, semester) pairs; each value is 'branch_id:semester_id'."""
    valid = {(r['branch_id'], r['semester_id'])
             for r in db.query('SELECT DISTINCT branch_id, semester_id FROM timetables WHERE is_deleted=0')}
    chosen = set()
    for value in request.form.getlist('pair'):
        branch, _, semester = value.partition(':')
        if branch.isdigit() and semester.isdigit() and (int(branch), int(semester)) in valid:
            chosen.add((int(branch), int(semester)))
    db.execute('DELETE FROM mail_semesters')
    if not chosen:
        # Switching off the last class switches student e-mails off altogether.
        db.execute('INSERT INTO mail_settings(id, student_mails) VALUES(1, 0) '
                   'ON CONFLICT(id) DO UPDATE SET student_mails=0')
        audit('admin.student_mails', 'mail_settings', 1, 'off')
        flash('Student e-mails are now off.', 'success')
        return redirect(url_for('admin.student_emails'))
    everyone = chosen == valid
    # "Every class" is stored as no rows, so classes added later are included.
    if not everyone:
        db.executemany('INSERT INTO mail_semesters(branch_id, semester_id) VALUES(?, ?)',
                       sorted(chosen))
    audit('admin.student_mail_terms', 'mail_settings', 1,
          'all classes' if everyone else ';'.join(f'{b}:{s}' for b, s in sorted(chosen)))
    flash('Student e-mails will go to all classes.' if everyone
          else 'Student e-mails will go to the selected semesters only.', 'success')
    return redirect(url_for('admin.student_emails'))


@bp.post('/question-sets/hod-extras')
@admin_or_dean
def update_hod_extras():
    value = request.form.get('enabled')
    if value not in ('0', '1'):
        abort(400)
    dean = services.question_scope_dean()
    if dean:
        db.execute('INSERT INTO shared_question_sets(set_key, revision, prompts_json) VALUES(?, 1, ?) '
                   'ON CONFLICT(set_key) DO UPDATE SET prompts_json=excluded.prompts_json',
                   (f'dean:{dean}:extras', value))
    else:
        db.execute('UPDATE question_permissions SET hod_extras=? WHERE id=1', (int(value),))
    state = 'enabled' if value == '1' else 'disabled'
    audit('admin.questions.hod_extras', 'question_permissions', 1, state)
    flash(f'Extra questions for HODs are now {state}.', 'success')
    return redirect(url_for('admin.question_sets', key=request.form.get('key')))


@bp.route('/question-sets', methods=['GET', 'POST'])
@admin_or_dean
def question_sets():
    sets = services.shared_question_sets()
    key = request.form['key'] if request.method == 'POST' else request.args.get('key', sets[0]['id'])
    selected = next((item for item in sets if item['id'] == key), None)
    creating = key == 'new'
    if creating:
        selected = dict(id='new', name='New question set', questions=[], revision=0)
    elif not selected:
        abort(404)
    categories = {'all': 'All faculty types', 'main': 'Theory Faculty',
                  'lab': 'Lab Faculty', 'second': 'Second Faculty'}
    name = ' '.join(request.form.get('name', '').split()) if creating else selected['name']
    category = request.form.get('category', 'all') if creating else selected.get('category')
    original = {kind: [q['text'] for q in selected['questions'] if q['qtype'] == kind]
                for kind in ('rating', 'text')}
    if request.method == 'POST':
        revision = request.form.get('revision', type=int)
        ratings = request.form.get('ratings', '')
        comments = request.form['comments']
        prompts = [line.strip() for line in ratings.splitlines() if line.strip()]
        notes = [line.strip() for line in comments.splitlines() if line.strip()]
        status = 400
        if creating:
            key = 'shared-custom-' + hashlib.sha256(name.casefold().encode()).hexdigest()
        if creating and (not name or len(name) > 80 or category not in categories):
            flash('Enter a set name of up to 80 characters and choose a faculty type.', 'error')
        elif creating and any(item['name'].casefold() == name.casefold() for item in sets):
            flash('That set name is already in use. Choose another name.', 'error')
        elif not prompts:
            flash('Enter at least one rating question.', 'error')
        elif revision != selected['revision']:
            status = 409
            flash('This set changed. Copy your edits and reload before publishing.', 'error')
        elif prompts == original['rating'] and notes == original['text']:
            flash('No questions have changed.', 'error')
        elif not services.publish_shared_questions(key, revision, prompts, notes,
                                                   name=name, category=category):
            status = 409
            flash('This set changed. Copy your edits and reload before publishing.', 'error')
        else:
            audit('admin.questions.publish', 'shared_question_sets', None,
                  f'{key} revision {revision + 1}')
            flash('Question set published for your departments.' if current_user()['role'] == 'dean'
                  else 'Question set published for all HODs.', 'success')
            return redirect(url_for('admin.question_sets', key=key))
    else:
        revision = selected['revision']
        ratings = '\n'.join(original['rating'])
        comments = '\n'.join(original['text'])
        status = 200
    return render_template('admin_question_sets.html', sets=sets, selected=selected,
                           hod_extras=services.hod_extras_allowed(),
                           revision=revision, ratings=ratings, comments=comments, original=original,
                           creating=creating, name=name, categories=categories, category=category), status


# --------------------------------------------------------------------------- #
# Student complaints (shared list and export, admin-only status updates)
# --------------------------------------------------------------------------- #
@bp.get('/student-complaints')
@admin_only
def student_complaints():
    return complaints.staff_list(current_user())


@bp.get('/student-complaints/export.xlsx')
@admin_only
def student_complaints_export():
    return complaints.export_xlsx(current_user())


@bp.post('/student-complaints/<int:complaint_id>/status')
@admin_only
def complaint_status(complaint_id):
    return complaints.update_status(current_user(), complaint_id)


@bp.post('/student-complaints/bulk-status')
@admin_only
def complaint_bulk_status():
    return complaints.bulk_update_status(current_user())


# --------------------------------------------------------------------------- #
# Dashboard
# --------------------------------------------------------------------------- #
@bp.route('/')
@admin_only
def dashboard():
    # Dean / department view filter. It only narrows what this page shows.
    all_branches = services.branches()
    deans = db.query("""SELECT id, name, role FROM users
        WHERE role='dean' AND is_active=1 ORDER BY name""")
    dean_id = request.args.get('dean_id', type=int)
    dean = next((d for d in deans if d['id'] == dean_id), None)
    departments = scoped_branches(dean, all_departments=True) if dean else all_branches
    branch_id = request.args.get('branch_id', type=int)
    department = next((b for b in departments if b['id'] == branch_id), None)
    branch_ids = None
    if department:
        branch_ids = [department['id']]
    elif dean:
        branch_ids = [b['id'] for b in departments]

    hod_names = {}
    for r in db.query("""SELECT x.branch_id, u.name FROM (
            SELECT hod_user_id AS uid, branch_id FROM hod_allocations
            UNION SELECT user_id AS uid, branch_id FROM user_department_scopes) x
            JOIN users u ON u.id=x.uid
            WHERE u.role='hod' AND u.is_active=1 ORDER BY u.name"""):
        hod_names.setdefault(r['branch_id'], []).append(r['name'])

    stats = services.dashboard_stats(branch_ids)
    report_forms = services.list_forms({'branch_ids': branch_ids}, limit=500)
    # Quick Actions open their pages already narrowed to the chosen department.
    scope_args = {'branch_id': department['id']} if department else {}
    return render_template('admin_dashboard.html', user=current_user(), stats=stats,
                           scope_args=scope_args,
                           years=services.academic_years(), semesters=services.semesters(),
                           branches=all_branches, deans=deans, dean=dean,
                           departments=departments, department=department,
                           hod_names=hod_names,
                           timetables=services.timetables(),
                           report_forms=report_forms)


# --------------------------------------------------------------------------- #
# Academic structure
# --------------------------------------------------------------------------- #
@bp.route('/academics')
@admin_only
def academics():
    return render_template('admin_academics.html', user=current_user(),
                           years=services.academic_years(), semesters=services.semesters(),
                           branches=services.branches())


@bp.route('/timetables')
@admin_only
def timetables():
    include_deleted = request.args.get('include_deleted') == '1'
    q = (request.args.get('q') or '').strip()
    rows = services.timetables(include_deleted=include_deleted)
    if q:
        rows = [r for r in rows if q.lower() in (r['code'] or '').lower()
                or q.lower() in (r['branch'] or '').lower()
                or q.lower() in (r['name'] or '').lower()]
    counts = {r['timetable_id']: r['c'] for r in db.query(
        'SELECT timetable_id, COUNT(*) c FROM class_sessions GROUP BY timetable_id')}
    students = {r['timetable_id']: r['c'] for r in db.query(
        'SELECT timetable_id, COUNT(*) c FROM enrollments GROUP BY timetable_id')}
    counts = {r['id']: counts.get(r['id'], 0) for r in rows}
    students = {r['id']: students.get(r['id'], 0) for r in rows}
    return render_template('admin_timetables.html', user=current_user(), rows=rows,
                           counts=counts, students=students, q=q,
                           include_deleted=include_deleted)


@bp.route('/timetables/<int:tid>')
@admin_only
def timetable_detail(tid):
    tt = db.query("""SELECT t.*, b.code AS branch, b.name AS branch_name,
            s.number AS semester, ay.name AS academic_year
        FROM timetables t JOIN department_labels b ON b.id=t.branch_id
        JOIN semesters s ON s.id=t.semester_id
        LEFT JOIN academic_years ay ON ay.id=t.academic_year_id WHERE t.id=?""", (tid,), one=True)
    if not tt:
        abort(404)
    sessions = services.sessions_for_timetable(tid, include_deleted=True)
    eligible = services.eligible_counts([s['id'] for s in sessions])
    students = db.query("""SELECT u.roll FROM enrollments e JOIN users u ON u.id=e.student_user_id
        WHERE e.timetable_id=? ORDER BY u.roll""", (tid,))
    return render_template('admin_timetable_detail.html', user=current_user(), tt=tt,
                           sessions=sessions, students=students, eligible=eligible)


def _branch_row(branch_id):
    """The branch picked on the dashboard (None when unset or unknown)."""
    if not branch_id:
        return None
    return db.query('SELECT id, code FROM department_labels WHERE id=?', (branch_id,), one=True)


@bp.route('/subjects')
@admin_only
def subjects():
    q = (request.args.get('q') or '').strip()
    branch_id = request.args.get('branch_id', type=int)
    rows = services.subjects_list(search=q or None, branch_id=branch_id)
    return render_template('admin_subjects.html', user=current_user(), rows=rows, q=q,
                           branch_id=branch_id, branch=_branch_row(branch_id))


@bp.route('/teachers/import', methods=['GET', 'POST'])
@admin_only
def teacher_master_import():
    from .teacher_master import InvalidWorkbook, import_teachers, read_teachers
    user = current_user()
    mode = (request.form if request.method == 'POST' else request.args).get('mode', 'add')
    if mode not in ('add', 'update', 'both'):
        abort(400)
    if request.method == 'GET':
        return render_template('admin_teacher_master.html', user=user, mode=mode)
    if mode == 'update':
        from .photos import update_from_workbook
        return update_from_workbook()
    combined = mode == 'both'
    upload = request.files.get('workbook')
    try:
        if not upload or not upload.filename.lower().endswith('.xlsx'):
            raise InvalidWorkbook('Choose an Excel workbook (.xlsx).')
        try:
            records = read_teachers(upload.read(), combined=combined)
        except InvalidWorkbook:
            raise
        except Exception:
            raise InvalidWorkbook('Cannot read this workbook. Use the Excel template.') from None
        created, updated, skipped = import_teachers(
            records, user['id'], combined=combined, overwrite=request.form.get('overwrite') == '1',
            update_emails=request.form.get('update_emails') == '1')
    except InvalidWorkbook as exc:
        flash(f'{exc} No changes saved.', 'error')
    except Exception:
        current_app.logger.exception('Teacher master import failed')
        flash('Teacher import failed. No changes saved.', 'error')
    else:
        audit('admin.teacher_master_import', 'users', None,
              f'{mode}: created {created}, updated {updated}, skipped {skipped}')
        summary = (f'Updated: {updated}. Unchanged or inactive: {skipped}.' if combined
                   else f'Existing teachers skipped: {skipped}.')
        flash(f'Teachers created: {created}. {summary}', 'success')
        # A missing photo never blocks a teacher; list them so photos can follow.
        from .photos import available_photo_codes
        have = available_photo_codes()
        missing = [(code, name) for _, code, name, *_ in records if code not in have]
        if not missing:
            return redirect(url_for('admin.teachers'))
        names = {r['emp_code'].strip().upper(): r['name'] for r in db.query(
            "SELECT emp_code, name FROM users WHERE role='teacher' AND emp_code IS NOT NULL")}
        return render_template('admin_teacher_master.html', user=user, mode=mode,
                               no_photo=[(code, names.get(code) or name) for code, name in missing])
    return render_template('admin_teacher_master.html', user=user, mode=mode), 422


def _teacher_directory():
    from . import photos
    q = (request.args.get('q') or '').strip()
    branch_id = request.args.get('branch_id', type=int)
    missing = request.args.get('missing') or None
    if missing not in (None, 'any', 'email', 'photo', 'both'):
        abort(400)
    teachers = services.teachers_list(search=q or None, branch_id=branch_id)
    codes = photos.available_photo_codes()
    rows = []
    for teacher in teachers:
        has_photo = photos.normalize_emp(teacher['emp_code']) in codes
        email_status = photos.teacher_email_status(teacher['email']) if missing else None
        if missing:
            needs_email = email_status != 'Email saved'
            if not {'any': needs_email or not has_photo, 'email': needs_email,
                    'photo': not has_photo, 'both': needs_email and not has_photo}[missing]:
                continue
        rows.append(dict(teacher, initials=photos.initials(teacher['name']),
                         has_photo=has_photo, email_status=email_status))
    if q:
        # "1" also matches 5910 or 6714: put that exact employee code first,
        # then codes that start with it. The sort keeps name order otherwise.
        want = q.upper()

        def rank(row):
            code = (row['emp_code'] or '').strip().upper()
            return 0 if code == want else 1 if code.startswith(want) else 2
        rows.sort(key=rank)
    return rows, q, branch_id, missing


@bp.get('/teachers/missing.xlsx')
@admin_only
def missing_teacher_template():
    from .photos import teacher_template_xlsx
    if not request.args.get('missing'):
        abort(400)
    rows, _, _, missing = _teacher_directory()
    return Response(teacher_template_xlsx(rows),
                    mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                    headers={'Content-Disposition': f'attachment; filename="teachers_missing_{missing}.xlsx"',
                             'Cache-Control': 'private, no-store'})


@bp.get('/teachers/verify.xlsx')
@admin_only
def teacher_verification_export():
    """Every imported employee record, for the college to check against its own list."""
    import io
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from . import photos
    teachers = services.teachers_list(search=(request.args.get('q') or '').strip() or None,
                                      branch_id=request.args.get('branch_id', type=int))
    codes = photos.available_photo_codes()
    book = Workbook()
    sheet = book.active
    sheet.title = 'Employees'
    head = ['S.No', 'Emp.Code', 'Emp.Name', 'Photo', 'Designation', 'Email', 'Email status',
            'Photo on file', 'Account', 'Classes', 'Subjects', 'College check (Correct / Wrong)',
            'Correction']
    sheet.append(head)
    for cell, width in zip(sheet[1], (7, 14, 32, 19, 28, 34, 18, 9, 11, 9, 9, 22, 30)):
        sheet.column_dimensions[cell.column_letter].width = width
        cell.font = Font(bold=True, color='FFFFFF')
        cell.fill = PatternFill('solid', fgColor='04529B')
        cell.alignment = Alignment(vertical='center', horizontal='center', wrap_text=True)
    sheet.freeze_panes = 'A2'
    positions = {}
    for number, t in enumerate(teachers, 1):
        code = photos.normalize_emp(t['emp_code'])
        sheet.append([number, str(t['emp_code'] or ''), t['name'] or '', None,
                      t['designation'] or '', t['email'] or '',
                      photos.teacher_email_status(t['email']),
                      'Yes' if code in codes else 'No',
                      'Active' if t['is_active'] else 'Inactive',
                      t['sessions'], t['subjects'], None, None])
        if code and code in codes:
            positions[code] = number + 1
        for cell in sheet[number + 1]:
            cell.alignment = Alignment(vertical='center', wrap_text=True)
            if isinstance(cell.value, str):
                cell.data_type = 's'      # never let a cell run as a formula
    if positions:
        photos._add_template_photos(sheet, positions)   # pictures go in column D
    sheet.auto_filter.ref = sheet.dimensions
    out = io.BytesIO()
    book.save(out)
    audit('admin.teacher_verification_export', 'users', None, f'{len(teachers)} employees')
    return Response(out.getvalue(),
                    mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                    headers={'Content-Disposition': 'attachment; filename="employees_for_verification.xlsx"',
                             'Cache-Control': 'private, no-store'})


@bp.route('/teachers')
@admin_only
def teachers():
    rows, q, branch_id, missing = _teacher_directory()
    return render_template('admin_teachers.html', user=current_user(), rows=rows, q=q, missing=missing,
                           branch_id=branch_id, branch=_branch_row(branch_id))


@bp.route('/teachers/<int:uid>')
@admin_only
def teacher_detail(uid):
    teacher = db.query("SELECT * FROM users WHERE id=? AND role='teacher'", (uid,), one=True)
    if not teacher:
        abort(404)
    sessions = services.admin_teacher_sessions(uid)
    eligible = services.eligible_counts([s['id'] for s in sessions])
    return render_template('admin_teacher_detail.html', user=current_user(),
                           teacher=teacher, sessions=sessions, eligible=eligible)


def _teacher_stats_page(teacher, *, is_admin, back_url, back_label, branch_ids=None,
                        exclude_archived=False, history_programs=None):
    """The teacher stats page, shared by Admin and Dean. branch_ids limits live scores."""
    uid = teacher['id']
    from .history_import import SCORE_ROWS
    rows = db.query(SCORE_ROWS + ' WHERE emp_code=? '
                    'ORDER BY program, semester, subject, batch', (teacher['emp_code'],))
    if history_programs is not None:
        rows = [r for r in rows if r['program'].strip().casefold() in history_programs]
    from .history_import import academic_year
    rows = [dict(r, year=academic_year(r['batch'])) for r in rows]
    averages = {}
    for phase in ('phase1', 'phase2'):
        values = [r[phase] for r in rows if r[phase] is not None]
        averages[phase] = round(sum(values) / len(values), 1) if values else None
    current = _current_phase_scores(
        uid, branch_ids=branch_ids, exclude_archived=exclude_archived,
        by_role=not is_admin or any(r['faculty_type'] for r in rows))
    overall = _overall_by_year(rows, current)
    groups = _subject_role_groups(overall) if not is_admin else []
    cards = _phase_cards(current, rows) if is_admin else []
    return render_template('admin_teacher_stats.html', user=current_user(),
                           teacher=teacher, rows=rows, averages=averages,
                           current=current, cards=cards, groups=groups,
                           overall=overall,
                           is_admin=is_admin, back_url=back_url, back_label=back_label)


@bp.route('/teachers/<int:uid>/stats')
@admin_only
def teacher_stats(uid):
    """One teacher's imported Phase 1 / Phase 2 percentages."""
    teacher = db.query("SELECT * FROM users WHERE id=? AND role='teacher'", (uid,), one=True)
    if not teacher:
        abort(404)
    return _teacher_stats_page(teacher, is_admin=True,
                               back_url=url_for('admin.teachers'), back_label='All teachers')


def _simple_overall(phase1, phase2):
    """Simple average of Phase 1 and Phase 2: each phase counts equally, whatever its answers."""
    values = [v for v in (phase1, phase2) if v is not None]
    return round(sum(values) / len(values), 1) if values else None


def _overall_by_year(rows, current):
    """One line per subject and academic year, from old data and current results."""
    def number(value):
        try:
            return float(str(value).rstrip('%'))
        except (TypeError, ValueError):
            return None  # 'No data', 'Not enough responses', blank
    out = []
    for source, items in (('Old data', rows), ('Current', current)):
        for r in items:
            p1, p2 = number(r.get('phase1')), number(r.get('phase2'))
            out.append({'source': source, 'semester': r.get('semester'), 'subject': r.get('subject'),
                        'department': r.get('program') or r.get('department'),
                        'role': r.get('faculty_type') or '',
                        'forms': r.get('forms') or {},
                        'year': r.get('year'), 'phase1': p1, 'phase2': p2,
                        'overall': _simple_overall(p1, p2)})
    return sorted(out, key=lambda o: (str(o['year']), str(o['subject'])), reverse=True)


def _annual_scores(entries):
    """Average available scores within each phase, then weight phases equally."""
    buckets = {}
    for entry in entries:
        year = entry['year'] or 'Unknown'
        phases = buckets.setdefault(year, {'phase1': [], 'phase2': []})
        for phase in phases:
            if entry.get(phase) is not None:
                phases[phase].append(entry[phase])
    points = []
    for year, phases in sorted(buckets.items()):
        point = {'year': year}
        for phase, scores in phases.items():
            point[phase] = round(sum(scores) / len(scores), 1) if scores else None
        point['overall'] = _simple_overall(point['phase1'], point['phase2'])
        points.append(point)
    # Rank scored years on the chart and individual phases in the history.
    years = [p['year'] for p in points if p['overall'] is not None and p['year'] != 'Unknown']
    phases = [(p['year'], key) for p in points for key in ('phase1', 'phase2')
              if p[key] is not None and p['year'] != 'Unknown']
    def recency(keys):
        return dict(zip(reversed(keys), ('current', 'previous')))
    year_colors = recency(years)
    phase_colors = recency(phases)
    for point in points:
        point['recency'] = year_colors.get(point['year'], 'older')
    for entry in entries:
        entry['phase_colors'] = {key: phase_colors.get((entry['year'], key), 'older')
                                 for key in ('phase1', 'phase2') if entry.get(key) is not None}
    # Keep the scale legible for both narrow and wide score ranges.
    import math
    scores = [p['overall'] for p in points if p['overall'] is not None]
    low = max(0, math.floor(min(scores, default=0) / 5) * 5 - 5)
    high = min(100, math.ceil(max(scores, default=100) / 5) * 5 + 5)
    step = 5 if high - low <= 30 else 10 if high - low <= 60 else 20
    low = low // step * step
    high = min(100, math.ceil(high / step) * step)
    for i, point in enumerate(points):
        point['x'] = 100 * i / (len(points) - 1) if len(points) > 1 else 50
        if point['overall'] is not None:
            point['y'] = 100 * (high - point['overall']) / (high - low)
    return dict(points=points, ticks=range(high, low - 1, -step))


def _subject_role_groups(entries):
    """Group Dean charts without assigning an ambiguous historical row to a role."""
    from .hod import COMPARISON_ROLE_ORDER
    roles = {}
    grouped = {}
    for entry in entries:
        key = ' '.join(entry['subject'].casefold().split())
        if entry['role']:
            roles.setdefault(key, set()).add(entry['role'])
    for entry in entries:
        key = ' '.join(entry['subject'].casefold().split())
        role = entry['role']
        candidates = roles.get(key, set())
        if not role and entry['source'] == 'Old data' and len(candidates) == 1:
            role = next(iter(candidates))
        group = grouped.setdefault((key, role), {
            'subject': entry['subject'], 'role': role, 'entries': []})
        group['entries'].append(entry)
    for group in grouped.values():
        group['annual'] = _annual_scores(group['entries'])
        group['entries'].sort(key=lambda e: (e['source'] == 'Current', str(e['year'])), reverse=True)
    return sorted(grouped.values(), key=lambda g: (
        COMPARISON_ROLE_ORDER.get(g['role'], 3), g['subject'].casefold()))


def _overall_points(points):
    """One overall point per academic year: the simple average of its Phase 1 and Phase 2 scores.

    Each phase counts equally whatever its number of answers. Used for the chart only;
    Latest, Previous, Change and Average are still worked out from the phase points.
    """
    by_year = {}
    year_forms = {}
    for p in points:
        phase = 'Phase 1' if p['name'].startswith('Phase 1') else 'Phase 2'
        by_year.setdefault((p['year'], p['current']), {}).setdefault(phase, []).append(p['score'])
        year_forms.setdefault((p['year'], p['current']), []).extend(p.get('forms', []))
    out = []
    for (year, current), phases in by_year.items():
        values = [sum(v) / len(v) for v in phases.values()]
        out.append({'name': 'Overall', 'year': year, 'score': round(sum(values) / len(values), 1),
                    'label': f'Overall · {year}', 'current': current, 'overall': True,
                    'forms': year_forms.get((year, current), [])})
    return out


def _phase_cards(current, previous):
    """One chart card per subject: imported points first, then current ones (green).

    Current rows join an imported card only when subject and semester match
    exactly one program; otherwise they get their own card per class and type.
    Every current point keeps its Lab / Second Faculty label.
    """
    from .hod import _chart_geometry

    def points_of(rows, is_current):
        points = []
        for r in sorted(rows, key=lambda r: str(r['year'])):
            for phase, name in (('phase1', 'Phase 1'), ('phase2', 'Phase 2')):
                try:
                    score = float(r[phase])
                except (TypeError, ValueError):
                    continue
                kind = r.get('kind') or ''
                short = {'Second Faculty': '2nd'}.get(kind, kind)
                points.append({
                    'name': f'{name} {short}'.strip(), 'year': r['year'], 'score': score,
                    'label': ' · '.join(x for x in (name, kind, str(r['year'])) if x),
                    'current': is_current, 'forms': (r.get('forms') or {}).get(phase, [])})
        return points

    def match_key(row):
        return (' '.join(str(row['subject']).split()).lower(), str(row['semester']))

    old = {}
    for r in previous:
        old.setdefault((r['program'], match_key(r), r.get('faculty_type') or ''), []).append(r)
    joined, alone = {}, {}
    for r in current:
        matches = [k for k in old if k[1] == match_key(r) and k[2] == (r.get('faculty_type') or '')]
        if len(matches) == 1:
            joined.setdefault(matches[0], []).append(r)
        else:
            alone.setdefault((match_key(r), r.get('department'), r.get('kind'),
                              r.get('class')), []).append(r)

    groups = []
    for key, rows in old.items():
        groups.append((rows[0], [key[0], f"Semester {rows[0]['semester']}", key[2].title()],
                       points_of(rows, False) + points_of(joined.get(key, []), True)))
    for rows in alone.values():
        r = rows[0]
        groups.append((r, ['Current feedback', r.get('kind'), r.get('department'),
                           f"Semester {r['semester']}",
                           f"Class {r['class']}" if r.get('class') else ''],
                       points_of(rows, True)))

    cards = []
    for first, meta, points in groups:
        if not points:
            continue
        chart_points = sorted(points + _overall_points(points),
                              key=lambda p: (str(p['year']), bool(p.get('overall'))))
        for number, point in enumerate(chart_points, start=1):
            point['round_no'] = number
        # wider chart when there are many points, so the labels do not overlap
        width = max(640, 80 * len(chart_points))
        chart = _chart_geometry({'rounds': chart_points, 'dept_average': {}, 'width': width})
        for dot, point in zip(chart['dots'], chart_points):
            dot.update(name=point['name'], year=point['year'], current=point['current'],
                       overall=bool(point.get('overall')), forms=point.get('forms', []))
        # the connecting line joins the phase points only; overall points stand alone
        chart['teacher_line'] = ' '.join(f"{d['x']},{d['y']}" for d in chart['dots'] if not d['overall'])
        chart['overall_line'] = ' '.join(f"{d['x']},{d['y']}" for d in chart['dots'] if d['overall'])
        before = points[-2] if len(points) > 1 else None
        cards.append({
            'subject': first['subject'], 'chart': chart,
            'meta': ' · '.join(str(x) for x in meta if x),
            'has_old': any(not p['current'] for p in points),
            'has_overall': any(p.get('overall') for p in chart_points),
            'has_current': any(p['current'] for p in points),
            'latest': points[-1], 'previous': before,
            'change': points[-1]['score'] - before['score'] if before else None,
            'average': sum(p['score'] for p in points) / len(points)})
    # subjects being taught right now (a current phase exists) come first
    cards.sort(key=lambda c: not c['has_current'])
    return cards


def _current_phase_scores(uid, branch_ids=None, exclude_archived=False, by_role=False):
    """Live scores, one row per academic year and subject for this teacher.

    Dean results separate faculty types, departments and semesters. Admin results
    pool all classes, timetables, Main / Second Faculty / Lab forms of the same subject
    and year are pooled: each phase is the simple average of the scores of every
    form in that phase that has enough responses. A phase with no usable score
    shows 'No data' or 'Not enough responses'.
    """
    from . import scoring
    if branch_ids is None:
        branch_ids = [b['id'] for b in db.query('SELECT id FROM branches')]
    forms = scoring.faculty_scores_for_branches(branch_ids, teacher_user_id=uid)
    if exclude_archived:
        from .hod import _hod_active_score_rows
        forms = _hod_active_score_rows(forms)
    if not forms:
        return []
    marks = ','.join('?' * len(forms))
    phases = {f['id']: f['phase'] for f in db.query(
        f'SELECT id, phase FROM feedback_forms WHERE id IN ({marks})',
        tuple(f['form_id'] for f in forms))}
    years = {y['id']: y['name'] for y in db.query('SELECT id, name FROM academic_years')}
    semesters = {x['id']: x['number'] for x in db.query('SELECT id, number FROM semesters')}
    departments = {b['id']: b['name'] or b['code']
                   for b in db.query('SELECT id, code, name FROM branches')}
    rows = {}
    for f in sorted(forms, key=lambda f: f['form_id']):
        phase = phases.get(f['form_id'])
        if phase not in ('phase1', 'phase2'):
            continue
        key = (years.get(f.get('academic_year_id'), ''), (f.get('subject_name') or '').strip().lower())
        role = (f.get('category') or '') if by_role else ''
        if by_role:
            key = (key[0], ' '.join(key[1].split()), role, f.get('branch_id') or 0, f.get('semester_id') or 0)
        row = rows.setdefault(key, {
            'faculty_type': role, 'class': '', 'department': '', 'year': key[0], 'semester': semesters.get(f.get('semester_id'), 0),
            'subject': f.get('subject_name') or '', 'kind': '',
            'scores': {'phase1': [], 'phase2': []}, 'missing': {'phase1': False, 'phase2': False},
            'departments': set(), 'forms': {'phase1': [], 'phase2': []}})
        row['departments'].add(departments.get(f.get('branch_id')) or f.get('branch_code') or '')
        score = f['overall_score']
        row['forms'][phase].append({
            'title': f.get('title') or '', 'closes': str(f.get('deadline_at') or ''),
            'responses': f.get('response_count', f.get('valid_responses', 0)) or 0,
            'counted': f.get('valid_responses', 0) or 0,
            'score': None if score is None else round(float(score), 1),
            'reason': f.get('reason') or '',
            'phase': phase, 'semester': semesters.get(f.get('semester_id'), ''),
            'subject': f.get('subject_name') or '',
            'department': departments.get(f.get('branch_id')) or f.get('branch_code') or '',
            'criteria': [{'text': c['text'], 'answers': c['valid_answers'], 'score': c['score'],
                          'counts': {k: v['count'] for k, v in c['distribution'].items()}}
                         for c in (f.get('criteria') or [])]})
        if score is None:
            row['missing'][phase] = True
        else:
            row['scores'][phase].append(float(score))
    out = []
    for key in sorted(rows):
        row = rows[key]
        result = {'class': '', 'department': ', '.join(sorted(d for d in row['departments'] if d)),
                  'year': row['year'], 'semester': row['semester'], 'subject': row['subject'],
                  'kind': row['faculty_type'].title(), 'faculty_type': row['faculty_type'], 'forms': row['forms']}
        for phase in ('phase1', 'phase2'):
            values = row['scores'][phase]
            if values:
                result[phase] = '%.1f' % (sum(values) / len(values))
            elif row['missing'][phase]:
                result[phase] = 'Not enough responses'
            else:
                result[phase] = 'No data'
        out.append(result)
    return out


@bp.route('/students')
@admin_only
def students():
    q = (request.args.get('q') or '').strip()
    branch_id = request.args.get('branch_id', type=int)
    rows = services.students_list(search=q or None, branch=branch_id)
    return render_template('admin_students.html', user=current_user(), rows=rows, q=q,
                           branch_id=branch_id, branches=services.branches())


@bp.route('/students/<int:uid>')
@admin_only
def student_detail(uid):
    student = db.query("SELECT * FROM users WHERE id=? AND role='student'", (uid,), one=True)
    if not student:
        abort(404)
    terms = services.student_terms(uid)
    selected = terms[0] if terms else None
    if 'timetable_id' in request.args:
        tid = request.args.get('timetable_id', type=int)
        selected = next((t for t in terms if t['timetable_id'] == tid), None)
        if not selected:
            abort(404)
    sessions, forms = [], []
    if selected:
        sessions = services.student_sessions(uid, timetable_id=selected['timetable_id'])
        forms = services.student_forms(uid, timetable_id=selected['timetable_id'])
    return render_template('admin_student_detail.html', user=current_user(),
                           student=student, sessions=sessions, forms=forms,
                           terms=terms, selected=selected)


@bp.route('/students/<int:uid>/clear-email', methods=['POST'])
@admin_only
def clear_student_email(uid):
    """Step A: the only way to change a confirmed student email. The student may then
    set one again, once, which locks it again."""
    target = db.query("SELECT * FROM users WHERE id=? AND role='student'", (uid,), one=True)
    if not target:
        abort(404)
    db.execute('UPDATE users SET email=NULL, email_verified=0 WHERE id=?', (uid,))
    audit('user.clear_email', 'users', uid, 'Administrator cleared the confirmed student email')
    flash(f'The confirmed email for {target["name"]} was cleared. They can set a new one at '
          f'their next login.', 'success')
    return redirect(request.referrer or url_for('admin.students'))


@bp.route('/students/<int:uid>/reset-authenticator', methods=['POST'])
@admin_only
def reset_student_authenticator(uid):
    """Step E: remove a student's authenticator (for a lost phone). The student sets up a
    new one after confirming their e-mail. The student is told by e-mail."""
    target = db.query("SELECT * FROM users WHERE id=? AND role='student'", (uid,), one=True)
    if not target:
        abort(404)
    removed = authenticator.remove_authenticator(uid)
    audit('user.authenticator_reset', 'users', uid,
          'Administrator reset the student authenticator' if removed
          else 'Administrator reset a student authenticator (none was set up)')
    try:
        sent = mailer.mute_for(target['role'], target['id']) or mailer.authenticator_notice(
            target['email'], target['name'], 'reset')
    except Exception:
        sent = False
    if not sent:
        audit('user.authenticator_notice_not_sent', 'users', uid,
              'Authenticator reset notice was not sent')
    flash(f'The authenticator for {target["name"]} was reset. They will set up a new one at '
          f'their next login.', 'success')
    return redirect(request.referrer or url_for('admin.students'))


# --------------------------------------------------------------------------- #
# Form builder
# --------------------------------------------------------------------------- #
@bp.route('/forms')
@admin_only
def forms():
    filters = {
        'q': (request.args.get('q') or '').strip() or None,
        'status': request.args.get('status') or None,
        'branch_id': request.args.get('branch_id', type=int),
        'semester_id': request.args.get('semester_id', type=int),
        'academic_year_id': request.args.get('academic_year_id', type=int),
        'timetable_id': request.args.get('timetable_id', type=int),
        'teacher_id': request.args.get('teacher_id', type=int),
        'deleted_only': request.args.get('include_deleted') == '1',
    }
    rows = [dict(r) for r in services.list_forms(filters)]
    ids = [r['id'] for r in rows]
    teachers = services.form_teachers_map(ids)
    counts = _form_section_counts(ids)
    for r in rows:
        r['teachers'] = teachers.get(r['id'], [])
        r['sections'], r['students'] = counts.get(r['id'], (0, 0))
    return render_template('admin_forms.html', user=current_user(), rows=rows, filters=filters,
                           years=services.academic_years(),
                           semesters=services.semesters(), branches=services.branches())


def _form_section_counts(form_ids):
    """{form_id: (sections, eligible students)} for the Feedback forms list."""
    out = {}
    ids = list(dict.fromkeys(form_ids))
    for i in range(0, len(ids), 400):
        chunk = ids[i:i + 400]
        ph = ','.join('?' * len(chunk))
        for r in db.query(f'SELECT form_id, COUNT(*) AS n FROM form_sessions '
                          f'WHERE form_id IN ({ph}) GROUP BY form_id', tuple(chunk)):
            out[r['form_id']] = (r['n'], 0)
        for r in db.query(f'SELECT form_id, COUNT(*) AS n FROM form_eligible_students '
                          f'WHERE form_id IN ({ph}) GROUP BY form_id', tuple(chunk)):
            out[r['form_id']] = (out.get(r['form_id'], (0, 0))[0], r['n'])
    return out


def _builder_context(form=None):
    default_branch = request.args.get('branch_id', type=int) if not form else None
    import json
    qjson = '[]'
    if form:
        questions = services.form_questions(form['id'])
        qjson = json.dumps([{
            'id': q['id'], 'text': q['text'], 'qtype': q['qtype'],
            'is_required': bool(q['is_required']),
            'options': [{'label': o['label'],
                         'value': o['value'] if o['value'] is not None else i + 1}
                        for i, o in enumerate(q['options'])],
        } for q in questions])
    return {
        'user': current_user(), 'form': form, 'form_questions_json': qjson,
        'years': services.academic_years(), 'semesters': services.semesters(),
        'branches': services.branches(), 'default_branch_id': default_branch,
    }


@bp.route('/forms/new')
@admin_only
def form_new():
    from .hod import _category_overview
    from .security import scoped_timetable_ids
    deans = db.query("SELECT id, name, emp_code FROM users WHERE role='dean' AND is_active=1 ORDER BY name")
    dean_id = request.args.get('dean_id', type=int)
    hod_id = request.args.get('hod_id', type=int)
    department_id = request.args.get('department_id', type=int)
    if dean_id and not any(d['id'] == dean_id for d in deans):
        abort(403)
    hods = _assigned_hods(dean_id) if dean_id else []
    hod = next((h for h in hods if h['id'] == hod_id), None)
    if hod_id and not hod:
        abort(403)
    branches = scoped_branches(hod, all_departments=True) if hod else []
    selection = dict(dean_id=dean_id, hod_id=hod_id, department_id=department_id)
    cards = []
    if department_id:
        if not any(b['id'] == department_id for b in branches):
            abort(403)
        cards = _category_overview([department_id], scoped_timetable_ids(hod))
    return render_template('admin_department_forms.html', deans=deans, hods=hods,
                           branches=branches, selection=selection, stats={'category_overview': cards})


def _assigned_hods(dean_id):
    return db.query("""SELECT h.id, h.role, h.name, h.emp_code FROM dean_hod_assignments a
                       JOIN users h ON h.id=a.hod_user_id AND h.role='hod' AND h.is_active=1
                       JOIN users d ON d.id=a.dean_user_id AND d.role='dean' AND d.is_active=1
                       WHERE d.id=? ORDER BY h.name, h.id""", (dean_id,))


def feedback_scope(dean_id, hod_id, department_id):
    """Recheck the hierarchy on every wizard page, preview and write."""
    hod = next((h for h in _assigned_hods(dean_id) if h['id'] == hod_id), None)
    if hod:
        for branch in scoped_branches(hod, all_departments=True):
            if branch['id'] == department_id:
                return hod, branch
    abort(403)


@bp.route('/forms/<int:fid>/edit')
@admin_only
def form_edit(fid):
    form = services.get_form(fid, include_deleted=True)
    if not form:
        abort(404)
    if form['status'] not in ('draft',):
        flash('Published forms can be edited, but existing responses are preserved. '
              'Changing questions after responses exist is not recommended.', 'error')
    return render_template('admin_form_builder.html', **_builder_context(form))


@bp.route('/forms/save', methods=['POST'])
@admin_only
def form_save():
    data = request.get_json(silent=True) or request.form.to_dict(flat=True)
    form_id = data.get('form_id')
    questions = data.get('questions') or []
    if isinstance(questions, str):
        import json
        try:
            questions = json.loads(questions)
        except Exception:
            questions = []
    scope = (data.get('scope') or 'session').strip().lower()
    if scope not in ('session', 'subject'):
        scope = 'session'
    payload = {
        'title': data.get('title'),
        'auth_required': data.get('auth_required'),
        'instructions': data.get('instructions'),
        'academic_year_id': _int(data.get('academic_year_id')),
        'semester_id': _int(data.get('semester_id')),
        'branch_id': _int(data.get('branch_id')),
        'timetable_id': _int(data.get('timetable_id')),
        'session_id': _int(data.get('session_id')),
        'scope': scope,
    }
    # Never rewrite the questions/configuration of a form that already has
    # responses: the historical answers must stay intact.
    existing_id = _int(form_id)
    deadline_at, deadline_err = services.resolve_deadline_for_save(
        data.get('deadline_at'),
        services.get_form(existing_id, include_deleted=True) if existing_id else None)
    if deadline_err:
        return jsonify(ok=False, errors=[deadline_err]), 400
    payload['deadline_at'] = deadline_at
    try:
        auth_problem = services.auth_setting_problem(existing_id, data.get('auth_required'))
    except ValueError as exc:
        return jsonify(ok=False, errors=[str(exc)]), 400
    if auth_problem:
        return jsonify(ok=False, errors=[auth_problem]), 409
    if existing_id and services.form_has_submissions(existing_id):
        return jsonify(ok=False, errors=[
            'This form already has student responses, so its questions and target cannot be '
            'changed. Create a new form instead to keep historical answers intact.']), 409

    if scope == 'subject':
        # ---- Subject-Only Mode: one form for a subject (optionally all timetables)
        subject_code = (data.get('subject_code') or '').strip()
        errors = []
        if not payload['academic_year_id']:
            errors.append('Select an academic year.')
        if not payload['semester_id']:
            errors.append('Select a semester.')
        if not payload['branch_id']:
            errors.append('Select a branch.')
        if not subject_code:
            errors.append('Select a subject.')
        if errors:
            return jsonify(ok=False, errors=errors), 400
        filters = services.subject_scope_filters(
            payload['academic_year_id'], payload['semester_id'], payload['branch_id'],
            payload['timetable_id'], subject_code)
        sessions = services.sessions_for_bulk(filters)
        if not sessions:
            return jsonify(ok=False, errors=[
                'No teaching sessions match that year, semester, branch, timetable and '
                'subject. Check the selection and try again.']), 400
        # Duplicate prevention: the same subject configuration must not create a
        # second form (guards repeated clicks / concurrent requests).
        dup = services.find_duplicate_subject_form(
            payload['academic_year_id'], payload['semester_id'], payload['branch_id'],
            payload['timetable_id'], subject_code,
            title=(payload.get('title') or '').strip() or 'Untitled feedback form')
        if dup and dup['id'] != existing_id:
            return jsonify(ok=False, duplicate=True, form_id=dup['id'], errors=[
                f'A feedback form for this exact configuration already exists '
                f'(#{dup["id"]}: {dup["title"]}). Open the existing form instead of '
                f'creating a duplicate.']), 409
        # A representative session keeps display and publication working while
        # form_sessions carries the full eligible population.
        payload.update(session_id=sessions[0]['id'], subject_code=subject_code,
                       subject_name=sessions[0]['subject_name'])
        session_ids = [s['id'] for s in sessions]
    else:
        if not payload['session_id']:
            return jsonify(ok=False, errors=[
                'Select a subject, teacher and period for this form.']), 400
        session = services.session(payload['session_id'])
        if not session:
            return jsonify(ok=False, errors=[
                'The selected teaching session no longer exists.']), 400
        payload.update(academic_year_id=session['year_id'], semester_id=session['semester_id'],
                       branch_id=session['branch_id'], timetable_id=session['tt_id'],
                       subject_code=session['subject_code'], subject_name=session['subject_name'])
        session_ids = [session['id']]
        category = (data.get('category') or 'main').strip().lower()
        if category in ('second', 'lab'):
            from . import feedback_categories as fc
            try:
                if category == 'lab':
                    t = fc.resolve_scope(fc.LAB, session['id'])
                else:
                    aid = _int(data.get('second_faculty_assignment_id'))
                    if not aid:
                        ids = fc.expected_categories(session['id'])['second']
                        if len(ids) != 1:
                            return jsonify(ok=False, errors=[
                                'Choose exactly one confirmed Second Faculty assignment '
                                'for this session.']), 400
                        aid = ids[0]
                    t = fc.resolve_scope(fc.SECOND, aid)
                    if t['session_id'] != session['id']:
                        return jsonify(ok=False, errors=[
                            'That Second Faculty assignment belongs to a different '
                            'session.']), 400
            except fc.ScopeError as exc:
                return jsonify(ok=False, errors=[exc.message]), exc.status if exc.status in (
                    400, 404, 409, 422) else 400
            payload.update(category=category, category_basis='declared',
                           lab_faculty_assignment_id=None,
                           second_faculty_assignment_id=(
                               t['assignment_id'] if category == 'second' else None))

    fid = services.save_form(payload, questions, current_user()['id'],
                             form_id=existing_id, session_ids=session_ids)
    audit('form.save', 'feedback_forms', fid,
          f'Saved draft ({scope}, {len(session_ids)} session(s))')
    return jsonify(ok=True, form_id=fid, scope=scope, sessions=len(session_ids))


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


@bp.route('/forms/<int:fid>/status', methods=['POST'])
@admin_only
def form_status(fid):
    status = request.form.get('status')
    form = services.get_form(fid)
    if not form or status not in ('open', 'closed', 'archived', 'draft'):
        abort(400)
    if status == 'open':
        errors = services.validate_form_for_publish(fid)
        if errors:
            for e in errors:
                flash(e, 'error')
            return redirect(url_for('admin.form_edit', fid=fid))
    try:
        category_forms.change_status(current_user(), fid, status)
    except ScopeError as exc:
        for e in (getattr(exc, 'errors', None) or [exc.message]):
            flash(e, 'error')
        return redirect(url_for('admin.forms'))
    flash(f'Form status updated to {status}.', 'success')
    return redirect(url_for('admin.forms'))


@bp.route('/forms/<int:fid>/deadline', methods=['POST'])
@admin_only
def form_deadline(fid):
    """Extend / change a form's deadline. A closed form moved into the future reopens."""
    form = services.get_form(fid)
    if not form or form['status'] == 'archived':
        abort(400)
    iso = services.parse_deadline_input(request.form.get('deadline_at'))
    err = services.deadline_error(iso)
    if err:
        flash(err, 'error')
        return redirect(url_for('admin.forms'))
    services.set_form_deadline(fid, iso)
    if form['status'] == 'closed':
        errors = services.validate_form_for_publish(fid)
        if errors:
            for e in errors:
                flash(e, 'error')
            flash('Deadline saved, but the form stays closed.', 'warning')
        else:
            services.set_form_status(fid, 'open')
            flash('Deadline extended and the form is open again.', 'success')
    else:
        flash('Deadline updated.', 'success')
    return redirect(url_for('admin.forms'))


@bp.route('/forms/<int:fid>/delete', methods=['POST'])
@admin_only
def form_delete(fid):
    return _request_form_deletion([fid])


@bp.route('/forms/delete-selected', methods=['POST'])
@admin_only
def forms_delete_selected():
    form_ids = []
    for value in request.form.getlist('form_ids'):
        form_id = _int(value)
        if form_id:
            form_ids.append(form_id)
    return _request_form_deletion(form_ids)


@bp.route('/forms/delete', methods=['GET', 'POST'])
@admin_only
def form_delete_confirm():
    admin = current_user()
    purpose = _form_delete_purpose(admin['id'])
    pending = verification.pending(admin['id'], purpose)
    ids = session.get('pending_form_deletion_ids') or []
    if request.method == 'GET':
        if not pending or not ids:
            flash('Request a confirmation code first.', 'error')
            return redirect(url_for('admin.forms'))
        masked = ', '.join(_mask_email(e.strip()) for e in pending['email'].split(','))
        return render_template('admin_forms_delete.html', count=len(ids), masked=masked)

    if not verification.check(admin['id'], purpose, request.form.get('code')):
        audit('admin.form_delete_failed', 'feedback_forms', None, 'Wrong or expired code')
        flash('Wrong or expired code. Request a new code and try again.', 'error')
        return redirect(url_for('admin.forms'))
    session.pop('pending_form_deletion_ids', None)
    deleted = services.bulk_soft_delete_forms(ids)
    flash(f'{deleted} form(s) archived (soft-deleted). Historical responses were preserved.',
          'success')
    audit('admin.forms_deleted', 'feedback_forms', None, f'Soft deleted {deleted} form(s)')
    return redirect(url_for('admin.forms'))


@bp.route('/forms/delete/resend', methods=['POST'])
@admin_only
def form_delete_resend():
    ids = session.get('pending_form_deletion_ids') or []
    if not ids:
        flash('Request a confirmation code first.', 'error')
        return redirect(url_for('admin.forms'))
    return _request_form_deletion(ids)


@bp.route('/forms/permanent-delete', methods=['GET', 'POST'])
@bp.route('/forms/<int:fid>/permanent-delete', methods=['GET', 'POST'])
@admin_only
def form_purge(fid=None):
    from html import escape
    admin = current_user()
    uid = admin['id']
    back = url_for('admin.forms', include_deleted=1)
    if fid is None:
        try:
            ids = sorted({int(value) for value in request.args.getlist('form_ids')})
        except ValueError:
            abort(400)
        if not ids or ids[0] <= 0 or ids[-1] > 2**63 - 1:
            abort(400)
        here = url_for('admin.form_purge', form_ids=ids)
    else:
        ids = [fid]
        here = url_for('admin.form_purge', fid=fid)
    state = services.deleted_forms_review(ids)
    if not state:
        if fid is not None:
            abort(404)
        flash('Some selected forms are no longer in Deleted forms. Nothing was deleted.', 'error')
        return redirect(back)
    label = (f"form #{ids[0]} ({state['forms'][0]['title']})" if len(ids) == 1 else
             f"{len(ids)} forms (IDs {', '.join(map(str, ids))})")
    recipients = _delete_otp_recipients()
    configured = bool(recipients and all(mailer.clean_email(r) for r in recipients)
                      and (current_app.testing or mailer.is_configured()))
    purpose = 'purge_form:' + state['digest']
    pending = session.get('form_purge') == [uid, purpose] and verification.pending(uid, purpose)
    if request.method == 'GET':
        teachers = services.form_teachers_map(ids)
        return render_template('admin_form_purge.html', user=admin, state=state, back=back, teachers=teachers,
                               configured=configured, pending=bool(pending))
    if not configured:
        abort(403)
    if request.form.get('digest') != state['digest']:
        flash('The selection changed. Review it again before deleting.', 'error')
        return redirect(here)
    action = request.form.get('action')
    address = ', '.join(recipients)
    if action == 'send':
        try:
            code = verification.issue(uid, purpose, address)
        except verification.Cooldown as exc:
            flash(f'Wait {exc.seconds} seconds before requesting another code.', 'error')
            return redirect(here)
        subject = 'Approve permanent feedback form deletion'
        text = (f"Admin {admin['username']} requested permanent deletion of {label} "
                f"and {state['submissions']} submissions. This cannot be undone.")
        minutes = verification.CODE_TTL_SECONDS // 60
        html = mailer.card(subject, mailer.para(escape(text)) +
                           mailer.code_box(code, danger=True, minutes=minutes), danger=True)
        if not all(mailer.send_email(r, subject, f'{text}\n\n{code}\nExpires in {minutes} minutes.', html)
                   for r in recipients):
            verification.discard(uid, purpose)
            flash('OTP delivery failed. Nothing was deleted.', 'error')
        else:
            session['form_purge'] = [uid, purpose]
            audit('admin.form_purge_requested', 'feedback_forms', fid, f'{len(ids)} form(s)')
            flash('OTP sent to the deletion approval mailbox.', 'success')
        return redirect(here)
    if action != 'delete' or not pending:
        abort(400)
    if verification.check(uid, purpose, request.form.get('code')) != address:
        flash('Invalid or expired OTP. Nothing was deleted.', 'error')
        return redirect(here)
    session.pop('form_purge', None)
    try:
        services.purge_deleted_forms(ids, state['digest'], admin)
    except lifecycle.LifecycleError as exc:
        flash(str(exc), 'error')
    else:
        flash(f'Form #{fid} permanently deleted.' if fid else f'{len(ids)} form(s) permanently deleted.', 'success')
    return redirect(back)


@bp.route('/forms/<int:fid>/restore', methods=['POST'])
@admin_only
def form_restore(fid):
    services.restore_form(fid)
    flash('Form restored.', 'success')
    return redirect(request.referrer or url_for('admin.forms'))


# --------------------------------------------------------------------------- #
# Bulk form generation
# --------------------------------------------------------------------------- #
@bp.route('/forms/bulk')
@admin_only
def bulk_forms():
    import json
    return render_template(
        'admin_bulk_forms.html', user=current_user(),
        years=services.academic_years(), semesters=services.semesters(),
        branches=services.branches(), timetables=services.timetables(),
        default_branch_id=request.args.get('branch_id', type=int),
        teachers=services.teachers_list(limit=1000), subjects=services.subjects_list(),
        default_questions_json=json.dumps(services.default_question_template()))


def _bulk_filters():
    return {
        'academic_year_id': request.args.get('academic_year_id', type=int),
        'semester_id': request.args.get('semester_id', type=int),
        'branch_id': request.args.get('branch_id', type=int),
        'timetable_id': request.args.get('timetable_id', type=int),
        'teacher_id': request.args.get('teacher_id', type=int),
        'subject_code': request.args.get('subject_code') or None,
    }


@bp.route('/api/bulk/preview')
@admin_only
def bulk_preview():
    return jsonify(services.bulk_preview(
        _bulk_filters(), title_pattern=request.args.get('title_pattern') or None))


@bp.route('/forms/bulk/create', methods=['POST'])
@admin_only
def bulk_create():
    data = request.get_json(silent=True) or {}
    filters = data.get('filters') or {}
    questions = data.get('questions') or services.default_question_template()
    status = data.get('status') or 'draft'
    if status not in ('draft', 'open'):
        status = 'draft'
    if not questions:
        return jsonify(ok=False, errors=['Add at least one question to the template.']), 400
    deadline_at = services.parse_deadline_input(data.get('deadline_at'))
    err = services.deadline_error(deadline_at)
    if err:
        return jsonify(ok=False, errors=[err]), 400
    try:
        auth_required = services.parse_auth_required(data.get('auth_required'))
    except ValueError as exc:
        return jsonify(ok=False, errors=[str(exc)]), 400
    result = services.bulk_create_forms(filters, questions, data.get('title_pattern'),
                                        status, current_user()['id'], deadline_at=deadline_at,
                                        auth_required=auth_required)
    return jsonify(ok=True, **result)


# --------------------------------------------------------------------------- #
# Submission tracking
# --------------------------------------------------------------------------- #
def _tracking_filters():
    return {
        'academic_year_id': request.args.get('academic_year_id', type=int),
        'semester_id': request.args.get('semester_id', type=int),
        'branch_id': request.args.get('branch_id', type=int),
        'timetable_id': request.args.get('timetable_id', type=int),
        'teacher_id': request.args.get('teacher_id', type=int),
        'subject_code': request.args.get('subject_code') or None,
        'status': request.args.get('status') or None,
        'form_id': request.args.get('form_id', type=int),
        'include_deleted': request.args.get('include_deleted') == '1',
    }


@bp.route('/tracking')
@admin_only
def tracking():
    filters = _tracking_filters()
    rows = services.tracking_rows(filters)
    totals = {
        'eligible': sum(r['eligible'] for r in rows),
        'submitted': sum(r['submitted'] for r in rows),
        'not_submitted': sum(r['not_submitted'] for r in rows),
    }
    totals['pct'] = round(totals['submitted'] * 100.0 / totals['eligible'], 1) if totals['eligible'] else 0.0
    selected = request.args.get('form_id', type=int)
    detail = None
    if selected:
        detail = next((r for r in rows if r['form']['id'] == selected), None)
    return render_template('admin_tracking.html', user=current_user(), rows=rows, totals=totals,
                           filters=filters, years=services.academic_years(),
                           semesters=services.semesters(), branches=services.branches(),
                           teachers=services.teachers_list(limit=1000),
                           subjects=services.subjects_list(),
                           timetables=services.timetables(include_deleted=True),
                           selected=selected, detail=detail)


@bp.route('/tracking/rolls')
@admin_only
def tracking_rolls():
    form_id = request.args.get('form_id', type=int)
    which = request.args.get('which', 'submitted')
    form = services.get_form(form_id, include_deleted=True) if form_id else None
    if not form:
        abort(404)
    if which == 'not_submitted':
        rolls = [r['roll'] for r in services.not_submitted_rolls(form_id)]
    else:
        rolls = [r['roll'] for r in services.submitted_rolls(form_id)]
    return jsonify(ok=True, form_id=form_id, which=which, count=len(rolls), rolls=rolls)


@bp.route('/tracking/export.csv')
@admin_only
def tracking_export():
    csv_text = services.tracking_csv(_tracking_filters())
    return Response(csv_text, mimetype='text/csv',
                    headers={'Content-Disposition': 'attachment; filename=submission_tracking.csv'})


@bp.route('/tracking/rolls.csv')
@admin_only
def tracking_rolls_export():
    form_id = request.args.get('form_id', type=int)
    which = request.args.get('which', 'submitted')
    csv_text = services.rolls_csv(form_id, which)
    return Response(csv_text, mimetype='text/csv',
                    headers={'Content-Disposition':
                             f'attachment; filename={which}_rolls_form{form_id}.csv'})


# --------------------------------------------------------------------------- #
# Result preview & publication
# --------------------------------------------------------------------------- #
def _admin_hods(dean_id=None):
    """Active HODs (optionally only those assigned to one Dean), in the shape the
    Dean performance page uses: {id, name, triples, branch_ids, timetable_ids, whole_dept}."""
    sql = """SELECT u.id, u.name, ha.academic_year_id AS ay, ha.branch_id AS br,
                    ha.semester_id AS sem, ha.timetable_id AS tt
             FROM users u LEFT JOIN hod_allocations ha ON ha.hod_user_id = u.id
             WHERE u.role='hod' AND u.is_active=1"""
    args = ()
    if dean_id:
        sql += " AND u.id IN (SELECT hod_user_id FROM dean_hod_assignments WHERE dean_user_id=?)"
        args = (dean_id,)
    hods = {}
    for r in db.query(sql + ' ORDER BY u.name, u.id', args):
        h = hods.setdefault(r['id'], {'id': r['id'], 'name': r['name'] or 'HOD',
                                      'triples': set(), 'branch_ids': set(),
                                      'timetable_ids': set(), 'whole_dept': False})
        if r['br'] is not None:
            h['triples'].add((r['ay'], r['br'], r['sem']))
            h['branch_ids'].add(r['br'])
            if r['tt'] is not None:
                h['timetable_ids'].add(r['tt'])
    for h in hods.values():
        if not h['branch_ids']:
            for b in db.query('SELECT branch_id FROM user_department_scopes WHERE user_id=?',
                              (h['id'],)):
                h['branch_ids'].add(b['branch_id'])
            h['whole_dept'] = True
    return list(hods.values())


def _optional_filter_options(scope_ids, hod_pick, semester_id, category, phase):
    """Choices for the optional filters (academic year, timetable, teacher, subject).

    Only what exists under the selected Dean / HOD / department, semester, faculty type and
    phase, so every option offered can actually have results.
    """
    from .dean import _hod_owns
    empty = dict(years=[], timetables=[], teachers=[], subjects=[])
    if not scope_ids:
        return empty
    where = [f"ff.branch_id IN ({','.join('?' * len(scope_ids))})", 'ff.is_deleted=0',
             "ff.status IN ('open','closed','archived')",
             'NOT ' + lifecycle.archived_form_clause('ff')]
    args = list(scope_ids)
    for column, value in (('semester_id', semester_id), ('category', category), ('phase', phase)):
        if value:
            where.append(f'ff.{column}=?')
            args.append(value)
    rows = [dict(r) for r in db.query(f"""
        SELECT DISTINCT ff.branch_id, ff.academic_year_id, ff.semester_id, ff.timetable_id,
               ff.snapshot_subject_code AS subject_code,
               COALESCE(NULLIF(TRIM(ff.snapshot_subject_name), ''),
                        TRIM(ff.subject_name)) AS subject_name,
               u.id AS teacher_user_id, u.name AS teacher_name
        FROM feedback_forms ff
        LEFT JOIN class_sessions cs ON cs.id = ff.session_id
        LEFT JOIN second_faculty_assignments sfa
               ON sfa.id = ff.second_faculty_assignment_id AND ff.category = 'second'
        LEFT JOIN users u ON u.id = (CASE WHEN ff.category = 'second'
                                          THEN sfa.second_teacher_user_id
                                          ELSE cs.teacher_user_id END)
        WHERE {' AND '.join(where)}""", tuple(args))]
    if hod_pick:
        rows = [r for r in rows if _hod_owns(hod_pick, r)]
    year_ids = {r['academic_year_id'] for r in rows if r['academic_year_id'] is not None}
    timetable_ids = {r['timetable_id'] for r in rows if r['timetable_id'] is not None}
    teachers = {r['teacher_user_id']: r['teacher_name'] for r in rows if r['teacher_user_id']}
    names = {}
    for r in sorted(rows, key=lambda r: r['subject_name'] or ''):
        code = (r['subject_code'] or '').strip()
        if code:
            names[code] = names.get(code) or r['subject_name'] or code
    # Two codes can share a name; show the code too so they can be told apart.
    repeats = Counter(n.lower() for n in names.values())
    subjects = sorted(
        ({'course_code': c, 'course_name': f'{n} ({c})' if repeats[n.lower()] > 1 else n}
         for c, n in names.items()), key=lambda s: s['course_name'].lower())
    return dict(
        years=[y for y in services.academic_years() if y['id'] in year_ids],
        timetables=[t for t in services.timetables() if t['id'] in timetable_ids],
        teachers=[{'id': i, 'name': n} for i, n in sorted(teachers.items(), key=lambda kv: (kv[1] or '').lower())],
        subjects=subjects)


def _keep_picked(options, academic_year_id, timetable_id, teacher_id, subject_code):
    """Add an explicitly picked value that is not on offer, so the page does not hide the filter."""
    if academic_year_id and academic_year_id not in {y['id'] for y in options['years']}:
        options['years'] += [y for y in services.academic_years() if y['id'] == academic_year_id]
    if timetable_id and timetable_id not in {t['id'] for t in options['timetables']}:
        options['timetables'] += [t for t in services.timetables() if t['id'] == timetable_id]
    if teacher_id and teacher_id not in {t['id'] for t in options['teachers']}:
        row = db.query("SELECT id, name FROM users WHERE id=? AND role='teacher'", (teacher_id,), one=True)
        if row:
            options['teachers'].append({'id': row['id'], 'name': row['name']})
    if subject_code and subject_code not in {s['course_code'] for s in options['subjects']}:
        row = db.query('SELECT subject_name FROM class_sessions WHERE subject_code=? LIMIT 1',
                       (subject_code,), one=True)
        options['subjects'].append({'course_code': subject_code,
                                    'course_name': row['subject_name'] if row else None})


def _performance_context(args):
    """Filters, scores and score bands of the admin Faculty Performance page (page and downloads)."""
    from . import scoring
    from .dean import _active_scores, _filter_semester_ids, _hod_owns, _performance_category, _performance_phase
    from .hod import SCORE_BANDS

    # Dean narrows HOD and Department; HOD narrows Department; all of them narrow Semester.
    deans = db.query("SELECT id, name, role, school_code, school_name FROM users WHERE role='dean' AND is_active=1 ORDER BY name")
    dean_id = args.get('dean_id', type=int)
    dean_pick = next((d for d in deans if d['id'] == dean_id), None)
    dean_id = dean_pick['id'] if dean_pick else None
    if dean_pick:
        departments = scoped_branches(dean_pick, all_departments=True)
    else:
        departments = services.branches()
    hods = _admin_hods(dean_id)
    hod_id = args.get('hod_id', type=int)
    hod_pick = next((h for h in hods if h['id'] == hod_id), None)
    hod_id = hod_pick['id'] if hod_pick else None
    if hod_pick:
        departments = [b for b in departments if b['id'] in hod_pick['branch_ids']]
    branch_id = args.get('branch_id', type=int)
    if branch_id not in {b['id'] for b in departments}:
        branch_id = None
    scope_ids = [branch_id] if branch_id else [b['id'] for b in departments]

    def _opt_int(name):
        return args.get(name, type=int) or None
    academic_year_id, timetable_id, teacher_id = (_opt_int(n) for n in
                                                  ('academic_year_id', 'timetable_id', 'teacher_id'))
    subject_code = (args.get('subject_code') or '').strip() or None

    semesters = services.semesters()
    if dean_pick or hod_pick or branch_id:
        allowed = _filter_semester_ids(scope_ids, hod_pick, academic_year_id)
        semesters = [s for s in semesters if s['id'] in allowed]
    semester_id = args.get('semester_id', type=int)
    if semester_id not in {s['id'] for s in semesters}:
        semester_id = None
    category = _performance_category(args)
    phase = _performance_phase(args)

    # An explicit "all" is a choice; a missing or stale value stays unselected.
    chosen = dict(dean_id=dean_id, hod_id=hod_id, branch_id=branch_id,
                  semester_id=semester_id, category=category, phase=phase)
    choices = {k: 'all' if args.get(k) == 'all' else v for k, v in chosen.items()}
    ready = all(choices.values())
    # The picked Dean / HOD / department has no active semester (e.g. its only term was archived).
    no_semesters = bool((dean_pick or hod_pick or branch_id) and not semesters)
    dept = next((b for b in departments if b['id'] == branch_id), None)
    who = (f"{dept['code']} ({dept['name']})" if dept else f"HOD {hod_pick['name']}" if hod_pick
           else f"Dean {dean_pick['name']}" if dean_pick else 'the selected department')
    semester_notice = (f'No active semesters for {who}. Its semester has been archived, '
                       'so there is nothing to show. Choose another department or HOD.'
                       if no_semesters else '')
    labels = (('dean_id', 'Dean'), ('hod_id', 'HOD'), ('branch_id', 'Department'),
              ('semester_id', 'Semester'), ('category', 'Faculty type'), ('phase', 'Phase'))
    missing = [label for key, label in labels if not choices.get(key)]
    # The optional filters follow the upper ones: only what exists under them is offered. A value
    # that is picked anyway (an old link) is still applied and stays visible in its list.
    options = _optional_filter_options(scope_ids, hod_pick, semester_id, category, phase)
    _keep_picked(options, academic_year_id, timetable_id, teacher_id, subject_code)
    optional = dict(academic_year_id=academic_year_id, timetable_id=timetable_id,
                    teacher_id=teacher_id, subject_code=subject_code)
    choices.update(optional)
    view = dict(deans=deans, hods=hods, branches=departments, semesters=semesters,
                filters=dict(chosen, **optional), choices=choices, ready=ready,
                years=options['years'], timetables=options['timetables'],
                teachers=options['teachers'], subjects=options['subjects'],
                dean_pick=dean_pick, hod_pick=hod_pick, no_semesters=no_semesters,
                semester_notice=semester_notice, missing=missing,
                rows=[], bands=[], summary=None)
    if args.get('options_only'):        # the page script refreshing the lists: nothing to score or draw
        view['ready'] = False
        return view
    if not ready:
        return view

    score_args = dict(academic_year_id=academic_year_id, semester_id=semester_id,
                      category=category, phase=phase, subject_code=subject_code,
                      teacher_user_id=teacher_id,
                      timetable_ids=[timetable_id] if timetable_id else None)
    score_args = {k: v for k, v in score_args.items() if v is not None}

    def _scoped(rows):
        return [r for r in rows if _hod_owns(hod_pick, r)] if hod_pick else list(rows)

    rows = _scoped(_active_scores(scope_ids, **score_args)) if scope_ids else []
    fids = [r['form_id'] for r in rows]
    elig_map = services.eligible_counts_for_forms(fids)
    fm_map = scoring.form_marks_bulk(fids, elig_map)
    scored = [r['overall_score'] for r in rows
              if not r.get('hidden') and r.get('overall_score') is not None]
    view['rows'] = rows
    view['summary'] = {
        'forms': len(rows),
        'faculty': len({r.get('teacher_user_id') for r in rows if r.get('teacher_user_id')}),
        'avg': round(sum(scored) / len(scored), 1) if scored else None,
        'responded': sum(fm_map[f]['students'] or 0 for f in fids),
    }

    # Score bands (same ranges as HOD and Dean): click a band to list its teachers.
    band_rows = [dict(r) for r in _scoped(
        _active_scores(scope_ids, min_responses=1, **score_args) if scope_ids else [])
        if r.get('overall_score') is not None]
    for r in band_rows:
        r['hod_names'] = ', '.join(h['name'] for h in hods if _hod_owns(h, r)) or '—'
    bands = []
    for key, label, lo, hi in SCORE_BANDS:
        members = sorted((r for r in band_rows
                          if (lo is None or r['overall_score'] > lo)
                          and (hi is None or r['overall_score'] <= hi)),
                         key=lambda r: r['overall_score'])
        bands.append({'key': key, 'label': label, 'rows': members, 'count': len(members)})
    view['bands'] = bands
    return view


@bp.route('/results')
@admin_only
def results():
    """Admin faculty performance: the Dean's page (same scoring service), with School and Dean filters."""
    view = _performance_context(request.args)
    band_key = (request.args.get('band') or '').strip()
    active = next((b for b in view['bands'] if b['key'] == band_key), None)
    return render_template('admin_results.html', user=current_user(), active=active,
                           band_key=band_key if active else '', **view)


def _all_branch_ids():
    return [b['id'] for b in services.branches()]


def _admin_result_report(teacher_id, form_id=None):
    """The HOD-style result report for one teacher; admin may open any department."""
    from .dean import _active_scores
    from .hod import _result_report
    branch_ids = _all_branch_ids()
    if form_id:
        if form_id not in {r['form_id'] for r in _active_scores(branch_ids, teacher_user_id=teacher_id)}:
            abort(404)
        form_ids = [form_id]
    else:
        rows = _active_scores(branch_ids, teacher_user_id=teacher_id, min_responses=1)
        form_ids = list(dict.fromkeys(r['form_id'] for r in rows))
        if not form_ids:
            abort(404)
    entries, comments, first = [], [], None
    for fid in form_ids:
        rep = _result_report(fid, branch_ids=branch_ids)
        if rep['row'].get('teacher_user_id') != teacher_id:
            abort(404)
        first = first or rep
        entries += rep['entries']
        comments.append((fid, rep['session_ids']))
    return first, entries, comments


@bp.route('/results/faculty/<int:teacher_id>')
@admin_only
def performance_result(teacher_id):
    """Result popup body for one teacher (same layout as the HOD and Dean popup)."""
    from .hod import _result_comments
    form_id = request.args.get('form_id', type=int)
    first, entries, per_form = _admin_result_report(teacher_id, form_id)
    comments = []
    for fid, session_ids in per_form:
        comments += _result_comments(fid, session_ids)
    return render_template(
        'hod_result_modal.html', entries=entries, comments=comments,
        teacher_name=first['teacher_name'], emp_code=first['emp_code'],
        pdf_url=url_for('admin.performance_result_pdf', teacher_id=teacher_id, form_id=form_id))


@bp.route('/results/faculty/<int:teacher_id>/pdf')
@admin_only
def performance_result_pdf(teacher_id):
    from . import teacher_report
    form_id = request.args.get('form_id', type=int)
    first, entries, _per_form = _admin_result_report(teacher_id, form_id)
    if not entries:
        abort(404)
    data = teacher_report.build_pdf([{
        'name': first['teacher_name'], 'emp_code': first['emp_code'], 'entries': entries}])
    audit('admin.result.pdf', 'users', teacher_id, 'Result PDF downloaded')
    return teacher_report.pdf_response(data, first['emp_code'] or first['teacher_name'])


@bp.route('/results/bands/download.<fmt>')
@admin_only
def performance_bands_download(fmt):
    """Download the score bands of the current filters (all bands, or one) as Excel or PDF."""
    from datetime import datetime
    from flask import Response
    from . import reports
    from .band_excel import download_disposition, enrich_band_rows
    from .hod import BAND_CATEGORY_LABELS
    if fmt not in ('xlsx', 'pdf'):
        abort(404)
    view = _performance_context(request.args)
    if not view['ready']:
        abort(400)
    all_bands = view['bands']
    key = (request.args.get('band') or 'all').strip()
    bands = all_bands if key == 'all' else [b for b in all_bands if b['key'] == key]
    if not bands:
        abort(404)
    band_name = 'All score bands' if key == 'all' else bands[0]['label']
    f, ch = view['filters'], view['choices']
    pick = lambda rows, k, label: next((x[label] for x in rows if x['id'] == f.get(k)), None)
    filter_lines = [
        f"Dean: {view['dean_pick']['name'] if view['dean_pick'] else 'All Deans'}",
        f"HOD: {view['hod_pick']['name'] if view['hod_pick'] else 'All HODs'}",
        f"Department: {pick(view['branches'], 'branch_id', 'code') or 'All departments'}",
        f"Semester: {('Semester ' + str(pick(view['semesters'], 'semester_id', 'number'))) if f.get('semester_id') else 'All semesters'}",
        f"Category: {BAND_CATEGORY_LABELS.get(f.get('category'), 'All')}",
        'Phase: ' + {'phase1': 'Phase 1', 'phase2': 'Phase 2'}.get(f.get('phase'), 'Both phases'),
        f'Score band: {band_name}',
    ]
    title = f'Teachers by Score Band — {band_name}'
    stamp = datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')
    footer = 'Faculty Feedback System — score band list (no student identities)'
    if fmt == 'xlsx':
        data = reports.build_band_list_xlsx(
            enrich_band_rows(bands), title, filter_lines + [f'Generated: {stamp}'], context=all_bands)
        mime = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    else:
        data = reports.build_band_list_pdf(
            bands, title, subtitle='Prepared for Admin', generated_at=stamp,
            filter_lines=filter_lines, notice='', footer=footer)
        mime = 'application/pdf'
    audit('admin.band.download', 'users', 0,
          f'Band {key}: {fmt}, {sum(len(b["rows"]) for b in bands)} row(s)')
    return Response(data, mimetype=mime, headers={
        'Content-Disposition': download_disposition(bands, title, fmt, all_bands),
        'Content-Length': str(len(data)), 'Cache-Control': 'no-store'})


@bp.route('/results/<int:fid>')
@admin_only
def result_detail(fid):
    form = services.get_form(fid, include_deleted=True)
    if not form:
        abort(404)
    stats = services.question_stats(fid)
    comments = services.suggestions_all(fid)
    pub = services.publication_info(fid, form['session_id']) if form['session_id'] else None
    return render_template('admin_result_detail.html', user=current_user(), form=form, stats=stats,
                           comments=comments, pub=pub,
                           responses=services.response_count(fid),
                           eligible=services.eligible_count_for_form(fid),
                           covered_sessions=services.form_sessions_rows(fid))


@bp.route('/results/<int:fid>/publish', methods=['POST'])
@admin_only
def result_publish(fid):
    form = services.get_form(fid)
    if not form:
        abort(404)
    if form['status'] == 'draft':
        flash('Publish the form before publishing its results.', 'error')
        return redirect(url_for('admin.result_detail', fid=fid))
    services.publish_results(fid, current_user()['id'])
    flash('Results published to the teacher.', 'success')
    return redirect(url_for('admin.result_detail', fid=fid))


@bp.route('/results/<int:fid>/unpublish', methods=['POST'])
@admin_only
def result_unpublish(fid):
    services.unpublish_results(fid, current_user()['id'])
    flash('Results unpublished. The teacher can no longer see them.', 'success')
    return redirect(url_for('admin.result_detail', fid=fid))


@bp.route('/results/publish-selected', methods=['POST'])
@admin_only
def results_publish_selected():
    """Change 6: Publish selected (or all) form results."""
    ids = request.form.getlist('form_ids')
    skip_zero = request.form.get('skip_zero') == '1'
    published = 0
    skipped = 0
    for raw in ids:
        try:
            fid = int(raw)
        except (TypeError, ValueError):
            continue
        form = services.get_form(fid)
        if not form or form['status'] == 'draft':
            skipped += 1
            continue
        if skip_zero:
            cnt = db.query('SELECT COUNT(*) c FROM submissions WHERE form_id=?',
                           (fid,), one=True)['c']
            if cnt == 0:
                skipped += 1
                continue
        services.publish_results(fid, current_user()['id'])
        published += 1
    flash(f'Published results for {published} form(s)'
          + (f'; skipped {skipped}.' if skipped else '.'), 'success')
    return redirect(url_for('admin.results'))


@bp.route('/results/publish-all', methods=['POST'])
@admin_only
def results_publish_all():
    """Change 6: Publish all unpublished non-draft forms (optionally skip 0 responses)."""
    skip_zero = request.form.get('skip_zero') == '1'
    rows = db.query(
        """SELECT ff.id FROM feedback_forms ff
           WHERE ff.is_deleted=0 AND ff.status IN ('open','closed','archived')
             AND (ff.published_at IS NULL OR ff.published_at='')""")
    published = 0
    skipped = 0
    for r in rows:
        fid = r['id']
        if skip_zero:
            cnt = db.query('SELECT COUNT(*) c FROM submissions WHERE form_id=?',
                           (fid,), one=True)['c']
            if cnt == 0:
                skipped += 1
                continue
        services.publish_results(fid, current_user()['id'])
        published += 1
    flash(f'Published results for {published} form(s)'
          + (f'; skipped {skipped} with 0 responses.' if skipped else '.'), 'success')
    return redirect(url_for('admin.results'))


# --------------------------------------------------------------------------- #
# Lookup APIs for the builder
# --------------------------------------------------------------------------- #
@bp.route('/api/timetables')
@admin_only
def api_timetables():
    year_id = request.args.get('year_id', type=int)
    semester_id = request.args.get('semester_id', type=int)
    branch_id = request.args.get('branch_id', type=int)
    where, args = ['t.is_deleted=0'], []
    if year_id:
        where.append('t.academic_year_id=?'); args.append(year_id)
    if semester_id:
        where.append('t.semester_id=?'); args.append(semester_id)
    if branch_id:
        where.append('t.branch_id=?'); args.append(branch_id)
    rows = db.query(f"""SELECT t.id, t.code, t.name, b.code AS branch
        FROM timetables t JOIN department_labels b ON b.id=t.branch_id
        WHERE {' AND '.join(where)} ORDER BY b.code, t.code""", tuple(args))
    return jsonify(timetables=[dict(r) for r in rows])


@bp.route('/api/sessions')
@admin_only
def api_sessions():
    timetable_id = request.args.get('timetable_id', type=int)
    if not timetable_id:
        return jsonify(sessions=[])
    rows = services.sessions_for_timetable(timetable_id)
    return jsonify(sessions=[{
        'id': r['id'], 'subject_code': r['subject_code'], 'subject_name': r['subject_name'],
        'teacher_name': r['teacher_name'] or 'Unassigned', 'period_no': r['period_no'],
        'label': f"Period {r['period_no']}: {r['subject_name']} ({r['subject_code']}) - "
                 f"{r['teacher_name'] or 'Unassigned'}"} for r in rows])


def _scope_filters_from_args():
    return services.subject_scope_filters(
        request.args.get('academic_year_id', type=int),
        request.args.get('semester_id', type=int),
        request.args.get('branch_id', type=int),
        request.args.get('timetable_id', type=int),
        request.args.get('subject_code') or None)


@bp.route('/api/subjects')
@admin_only
def api_subjects():
    """Distinct subjects taught within the selected academic configuration."""
    return jsonify(subjects=services.subjects_for_scope(_scope_filters_from_args()))


@bp.route('/api/subject/preview')
@admin_only
def api_subject_preview():
    """Eligible-student preview for a subject-scoped form (same rule as publish)."""
    return jsonify(services.subject_scope_preview(_scope_filters_from_args()))


# --------------------------------------------------------------------------- #
# PDF student reports (submitted / not submitted)
# --------------------------------------------------------------------------- #
def _report_filters():
    return {
        'academic_year_id': request.args.get('academic_year_id', type=int),
        'semester_id': request.args.get('semester_id', type=int),
        'branch_id': request.args.get('branch_id', type=int),
        'timetable_id': request.args.get('timetable_id', type=int),
        'teacher_id': request.args.get('teacher_id', type=int),
        'subject_code': request.args.get('subject_code') or None,
        'status': request.args.get('status') or None,
        'form_id': request.args.get('form_id', type=int),
    }


def _report_meta(filters, forms):
    meta = []
    if len(forms) == 1:
        f = forms[0]
        meta.append(('Feedback form', f"{f['title']} (#{f['id']})"))
        meta.append(('Subject', f"{f['subject_name'] or '—'} ({f['subject_code'] or '—'})"))
        meta.append(('Academic year', f['academic_year'] or f['snapshot_academic_year'] or '—'))
        meta.append(('Semester', f['semester'] or f['snapshot_semester'] or '—'))
        meta.append(('Branch', f['branch'] or f['snapshot_branch'] or '—'))
        subject_scope = (f['scope'] or 'session') == 'subject'
        timetable = f['timetable'] or f['snapshot_timetable']
        meta.append(('Timetable / Section',
                     'All timetables' if (subject_scope and not f['timetable_id'])
                     else (timetable or '—')))
    else:
        meta.append(('Feedback forms', f'{len(forms)} matching the filters'))
        meta.append(('Subject', filters.get('subject_code') or 'All'))
    return meta


def _student_report_pdf(which):
    filters = _report_filters()
    forms = services.report_forms(filters)
    if not forms:
        flash('No feedback forms match the selected filters, so no report was generated. '
              'Choose a form (and academic configuration) and try again.', 'error')
        return redirect(url_for('admin.dashboard'))
    rows = services.report_rows(forms, which)
    submitted = which == 'submitted'
    title = ('Students who submitted feedback' if submitted
             else 'Eligible students who have not submitted feedback')
    subtitle = ('Completion report generated from live submission-tracking records.'
                if submitted else
                'Pending report: eligible students with no recorded submission.')
    generated = datetime.now().strftime('%Y-%m-%d %H:%M')
    from .reports import build_student_report
    pdf = build_student_report(
        rows, _report_meta(filters, forms), title, subtitle=subtitle,
        generated_at=generated,
        footer='Faculty Feedback System — completion data only (responses stay anonymous)')
    fname = ('submitted' if submitted else 'not_submitted')
    fname += f'_students_{datetime.now():%Y%m%d}.pdf'
    return Response(pdf, mimetype='application/pdf',
                    headers={'Content-Disposition': f'attachment; filename="{fname}"'})


@bp.route('/reports/submitted-students.pdf')
@admin_only
def report_submitted_pdf():
    """Download the report of students who submitted feedback."""
    return _student_report_pdf('submitted')


@bp.route('/reports/not-submitted-students.pdf')
@admin_only
def report_not_submitted_pdf():
    """Download the report of eligible students who have not submitted feedback."""
    return _student_report_pdf('not_submitted')


@bp.route('/audit')
@admin_only
def audit_log():
    rows = db.query('SELECT * FROM audit_log ORDER BY id DESC')
    return render_template('admin_audit.html', user=current_user(), rows=rows)


def _current_academic_year():
    """Default 'YYYY-YY' for the form: the year that started most recently in June."""
    now = datetime.now()
    start = now.year if now.month >= 6 else now.year - 1
    return f'{start}-{str(start + 1)[-2:]}'


@bp.route('/import', methods=['GET', 'POST'])
@admin_only
def import_excel():
    """Upload a semester timetable workbook (.xlsx) and load it into the system."""
    from .import_data import (ImportErrorReport, list_timetable_imports, read_upload,
                              run_upload_import, summarize, unassigned_hod_terms,
                              validate_semester_year)

    form = {'semester': request.form.get('semester', ''),
            'academic_year': request.form.get('academic_year') or _current_academic_year()}
    ctx = {'user': current_user(), 'form': form, 'preview': None, 'result': None,
           'problems': [], 'years': services.academic_years(),
           'imports': list_timetable_imports(db.get_db()),
           'unassigned': unassigned_hod_terms(db.get_db())}
    if request.method == 'GET':
        return render_template('admin_import.html', **ctx)

    upload = request.files.get('workbook')
    try:
        semester, year = validate_semester_year(form['semester'], form['academic_year'])
        raw, branch_names, report = read_upload(upload)
    except ImportErrorReport as exc:
        ctx['problems'] = exc.problems
        return render_template('admin_import.html', **ctx), 400

    if request.form.get('action') != 'import':
        ctx['preview'] = summarize(raw, report)
        return render_template('admin_import.html', **ctx)

    status, problems, stats = run_upload_import(
        current_app._get_current_object(), raw, branch_names, report, semester, year,
        upload.filename)
    if problems:
        ctx['problems'] = problems
        return render_template('admin_import.html', **ctx), status
    audit('import_timetable', 'timetable', None,
          f"{upload.filename} -> semester {semester}, {year}: {stats['rows']} rows, "
          f"{stats['students']} students, {stats['sessions']} sessions")
    ctx['result'] = dict(stats, semester=semester, academic_year=year,
                         warnings=report['warnings'], filename=upload.filename)
    ctx['years'] = services.academic_years()
    ctx['imports'] = list_timetable_imports(db.get_db())     # now includes the new file
    ctx['unassigned'] = unassigned_hod_terms(db.get_db())
    return render_template('admin_import.html', **ctx)


def _dean_branch_ids():
    """Departments a Dean may manage here; None for an Admin (no limit)."""
    user = current_user()
    if user['role'] != 'dean':
        return None
    return {b['id'] for b in scoped_branches(user)}


def _require_own_terms(tokens):
    allowed = _dean_branch_ids()
    if allowed is None:
        return
    for token in tokens:
        try:
            key = lifecycle.parse_term(token)
        except lifecycle.LifecycleError:
            continue                    # the route reports a malformed token itself
        if key[2] not in allowed:
            abort(403)


@bp.route('/semesters')
@admin_or_dean
def semesters():
    """Semester lifecycle: every term with its status, readiness and archive controls."""
    conn = db.get_db()
    ay = _int(request.args.get('academic_year_id'))
    status = request.args.get('status') or ''
    terms = lifecycle.list_terms(conn, academic_year_id=ay)
    allowed = _dean_branch_ids()
    if allowed is not None:
        terms = [t for t in terms if lifecycle.parse_term(t['token'])[2] in allowed]
    if status in ('active', 'archived'):
        terms = [t for t in terms if t['status'] == status]
    return render_template('admin_semesters.html', user=current_user(), terms=terms,
                           years=services.academic_years(), sel_year=ay, sel_status=status)


@bp.route('/semesters/<token>/delete', methods=['GET', 'POST'])
@admin_or_dean
def semester_delete(token):
    """Review one term, request approval, then verify an OTP before any deletion."""
    _require_own_terms([token])
    from . import semester_delete as purge
    from html import escape
    admin = current_user()
    conn = db.get_db()
    back = url_for('admin.semesters')
    here = url_for('admin.semester_delete', token=token)
    # A Dean approves with a code sent to their own account e-mail; an Admin keeps the approval mailbox.
    by_dean = admin['role'] == 'dean'
    if by_dean:
        row = db.query('SELECT email FROM users WHERE id=?', (admin['id'],), one=True)
        own = ((row['email'] if row else '') or '').strip()
        recipients = [own] if '@' in own else []
    else:
        recipients = _delete_otp_recipients()
    configured = (recipients and all(mailer.clean_email(r) for r in recipients)
                  and (current_app.testing or mailer.is_configured()))
    uid = admin['id']
    try:
        key = lifecycle.parse_term(token)
        if token != lifecycle.term_token(*key):
            abort(404)
        action = request.form.get('action') if request.method == 'POST' else None
        if request.method == 'POST' and action not in ('send', 'delete'):
            abort(400)
        if action and not configured:
            raise lifecycle.LifecycleError(
                'Add an email to your Dean account to delete a semester.' if by_dean and not recipients
                else 'Deletion requires DELETE_OTP_EMAIL and configured mail delivery.')
        pending = session.get('semester_delete') or {}
        if action == 'delete':
            if (pending.get('token') != token or pending.get('uid') != uid
                    or pending.get('mode') not in ('keep', 'discard')):
                raise lifecycle.LifecycleError('Request a deletion code for this semester first.')
            mode = pending['mode']
            purpose = pending['purpose']
            approved = verification.check(uid, purpose, request.form.get('code'))
            if not approved or approved != ', '.join(recipients):
                audit('admin.semester_delete_failed', 'semester_lifecycle', None, token)
                flash('Invalid or expired OTP. No records were deleted.', 'error')
                return redirect(here)
            session.pop('semester_delete', None)
            state = purge.review(conn, key, lock=True)
            if state['digest'] != pending['digest']:
                raise lifecycle.LifecycleError('The semester changed. Review it and request a fresh OTP.')
            purge.remove(conn, state, mode == 'keep', admin)
            conn.commit()
            message = (f"Saved {state['percentages']} teacher phase percentages."
                       if mode == 'keep' else 'No new percentages were saved.')
            flash(f"Deleted {state['term']['label']}. {message}", 'success')
            return redirect(back)

        state = purge.review(conn, key)
        if action == 'send':
            mode = request.form.get('mode')
            if mode not in ('keep', 'discard') or request.form.get('digest') != state['digest']:
                raise lifecycle.LifecycleError('Review the current semester and choose whether to save percentages.')
            purpose = f"delete_term:{state['digest']}:{mode}"
            try:
                code = verification.issue(uid, purpose, ', '.join(recipients))
            except verification.Cooldown as exc:
                flash(f'Wait {exc.seconds} seconds before requesting another OTP.', 'error')
                return redirect(here)
            label = state['term']['label']
            summary = (f"Save {state['percentages']} teacher phase percentages first."
                       if mode == 'keep' else 'Discard teacher scores for this semester.')
            text = (f"{'Dean' if by_dean else 'Administrator'} {admin['username']} requested permanent deletion of {label}. "
                    f"This includes {len(state['ids'])} feedback forms, "
                    f"{state['counts']['Submissions']} submissions and "
                    f"{state['counts']['Management suggestions']} suggestions. {summary}")
            minutes = verification.CODE_TTL_SECONDS // 60
            subject = 'Approve permanent semester deletion'
            warning = f'Expires in {minutes} minutes. Only approve if the semester and score choice are correct.'
            html = mailer.card(subject, mailer.para(escape(text)) + mailer.code_box(code, danger=True, minutes=minutes)
                               + mailer.para(warning), danger=True)
            if not all(mailer.send_email(r, subject, f'{text}\n\n{code}\n\n{warning}', html) for r in recipients):
                verification.discard(uid, purpose)
                raise lifecycle.LifecycleError('OTP delivery failed. Nothing was deleted.')
            session['semester_delete'] = dict(uid=uid, token=token, digest=state['digest'],
                                               mode=mode, purpose=purpose)
            audit('admin.semester_delete_requested', 'semester_lifecycle', None, f'{token} {mode}')
            flash('OTP sent to your Dean account email.' if by_dean
                  else 'OTP sent to the deletion approval mailbox.', 'success')
            return redirect(here)

        mode = None
        if (pending.get('token') == token and pending.get('uid') == uid
                and pending.get('digest') == state['digest']
                and verification.pending(uid, pending['purpose'])):
            mode = pending['mode']
        return render_template('admin_semester_delete.html', user=admin, state=state, mode=mode,
                               configured=configured, by_dean=by_dean, masked=', '.join(_mask_email(r) for r in recipients))
    except lifecycle.LifecycleError as exc:
        conn.rollback()
        flash(str(exc), 'error')
    except Exception:
        conn.rollback()
        current_app.logger.error('Semester deletion failed for %s', token)
        flash('Semester deletion failed. No semester records were removed.', 'error')
    return redirect(back)



@bp.route('/semesters/archive', methods=['POST'])
@admin_or_dean
def semester_archive():
    _require_own_terms(request.form.getlist('term'))
    try:
        done = lifecycle.archive_terms(
            db.get_db(), request.form.getlist('term'), current_user(),
            note=request.form.get('note'),
            acknowledge_warnings=request.form.get('acknowledge') == '1')
    except lifecycle.LifecycleError as exc:
        flash(str(exc), 'error')
        for problem in exc.problems:
            flash(problem, 'error')
        return redirect(url_for('admin.semesters'))
    flash('Archived: ' + '; '.join(d['label'] for d in done) +
          '. All feedback and history were kept; new feedback is no longer accepted.', 'success')
    _flash_unreached(unarchive_requests.notify_status(
        db.get_db(), [lifecycle.parse_term(d['token']) for d in done], 'archived',
        current_user(), link=url_for('hod.import_semester', _external=True)))
    return redirect(url_for('admin.semesters', status='archived'))


@bp.route('/semesters/restore', methods=['POST'])
@admin_or_dean
def semester_restore():
    _require_own_terms([request.form.get('term')])
    try:
        label = lifecycle.restore_term(db.get_db(), request.form.get('term'),
                                       current_user(), request.form.get('reason'))
    except lifecycle.LifecycleError as exc:
        flash(str(exc), 'error')
        return redirect(url_for('admin.semesters', status='archived'))
    flash(f'{label} is active again.', 'success')
    conn, admin = db.get_db(), current_user()
    key = lifecycle.parse_term(request.form.get('term'))
    unarchive_requests.close_pending_for_term(conn, key, admin)    # a HOD's request is now moot
    _flash_unreached(unarchive_requests.notify_status(
        conn, [key], 'restored', admin, link=url_for('hod.import_semester', _external=True),
        reason=(request.form.get('reason') or '').strip()[:500] or None))
    return redirect(url_for('admin.semesters'))


def _flash_unreached(names):
    """Tell the administrator which HODs the notice e-mail could not reach (the change itself
    is already saved)."""
    if names:
        flash('The notice e-mail could not be sent to: ' + ', '.join(names) + '.', 'warning')


@bp.route('/semesters/requests')
@admin_only
def semester_requests():
    """HOD requests to unarchive a semester: the ones waiting, and recent decisions."""
    conn = db.get_db()
    return render_template('admin_unarchive_requests.html', user=current_user(),
                           pending=unarchive_requests.list_pending(conn),
                           decided=unarchive_requests.list_decided(conn))


def _decide_request(request_id, approve):
    conn, admin = db.get_db(), current_user()
    try:
        result = unarchive_requests.decide(conn, request_id, admin, approve,
                                           request.form.get('note'))
    except lifecycle.LifecycleError as exc:
        flash(str(exc), 'error')
        return redirect(url_for('admin.semester_requests'))
    if approve:
        flash(f"{result['label']} is active again. The HOD has been notified.", 'success')
    else:
        flash(f"Request for {result['label']} rejected. The HOD has been notified.", 'success')
    _flash_unreached(unarchive_requests.notify_decision(
        conn, result, admin, link=url_for('hod.import_semester', _external=True)))
    return redirect(url_for('admin.semester_requests'))


@bp.post('/semesters/requests/<int:request_id>/approve')
@admin_only
def semester_request_approve(request_id):
    return _decide_request(request_id, True)


@bp.post('/semesters/requests/<int:request_id>/reject')
@admin_only
def semester_request_reject(request_id):
    return _decide_request(request_id, False)


@bp.get('/old-scores/template.xlsx')
@admin_only
def old_scores_template():
    from .history_import import blank_template_xlsx
    return Response(blank_template_xlsx(),
                    mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                    headers={'Content-Disposition': 'attachment; filename="old_teacher_scores_template.xlsx"'})


@bp.route('/old-scores', methods=['GET', 'POST'])
@admin_only
def old_scores():
    """Check, import and view old Phase 1 / Phase 2 teacher scores."""
    from . import history_import as hi

    ctx = {'user': current_user(), 'preview': None, 'result': None, 'problems': []}
    status = 200
    if request.method == 'POST' and request.form.get('action') == 'delete':
        return _delete_old_scores()
    if request.method == 'POST':
        upload = request.files.get('workbook')
        try:
            if not upload or not upload.filename:
                raise hi.HistoryError(['Choose an Excel (.xlsx) file first.'])
            if not upload.filename.lower().endswith('.xlsx'):
                raise hi.HistoryError(['Only .xlsx files are accepted.'])
            rows = hi.read_scores(upload.read())
            if request.form.get('action') == 'import':
                stats = hi.save_scores(db.get_db(), rows, current_user()['id'])
                audit('import_old_scores', 'historical_scores', None,
                      f"{upload.filename}: {stats['added']} added, {stats['updated']} updated")
                ctx['result'] = dict(stats, filename=upload.filename)
            else:
                ctx['preview'] = hi.summarize(rows)
        except hi.HistoryError as exc:
            ctx['problems'] = exc.problems
            status = 400
    ctx['scores'] = [dict(r, year=hi.academic_year(r['batch'])) for r in db.query(
        hi.SCORE_ROWS + ' ORDER BY program, teacher_name, semester, subject, batch, faculty_type')]
    return render_template('admin_old_scores.html', **ctx), status


def _delete_old_scores():
    """Delete the ticked old Phase 1 / Phase 2 rows (the typed word is re-checked here)."""
    from . import history_import as hi
    back = redirect(url_for('admin.old_scores'))
    if (request.form.get('confirm') or '').strip() != 'DELETE':
        flash('Nothing was deleted. Type DELETE to confirm.', 'error')
        return back
    try:
        ids = hi.parse_ids(request.form.get('ids'))
    except hi.HistoryError as exc:
        flash(exc.problems[0], 'error')
        return back
    if not ids:
        flash('Tick at least one row to delete.', 'error')
        return back
    try:
        removed = hi.delete_scores(db.get_db(), ids)
    except Exception as exc:
        current_app.logger.exception('Deleting old teacher scores failed')
        flash(f'Deletion failed and nothing was removed: {exc}', 'error')
        return back
    audit('delete_old_scores', 'historical_scores', None, f'{removed} rows deleted')
    if removed:
        flash(f"{removed} old-score row{'s were' if removed != 1 else ' was'} permanently "
              'deleted. Current feedback was not changed.', 'success')
    else:
        flash('Those rows were already deleted.', 'info')
    return back


def _import_delete_purpose(import_id):
    return f'delete_import:{import_id}'


def _completed_import_or_redirect(import_id):
    """(row, None) for a deletable import, else (None, redirect response)."""
    from .import_data import get_timetable_import
    row = get_timetable_import(db.get_db(), import_id)
    if not row:
        flash('That imported file no longer exists.', 'error')
        return None, redirect(url_for('admin.import_excel'))
    if row['status'] != 'completed':
        flash('Only completed imports can be deleted.', 'error')
        return None, redirect(url_for('admin.import_excel'))
    return row, None


@bp.route('/import/<int:import_id>/clear-stuck', methods=['POST'])
@admin_only
def import_clear_stuck(import_id):
    """Remove the history row of an import that never finished. No data is deleted."""
    from .import_data import clear_stuck_timetable_import
    name = clear_stuck_timetable_import(db.get_db(), import_id)
    if name:
        audit('import_clear_stuck', 'timetable', import_id, name)
        flash('Unfinished import entry removed. No imported data was deleted.', 'success')
    else:
        flash('Only an import unfinished for more than an hour can be cleared.', 'error')
    return redirect(url_for('admin.import_excel'))


@bp.route('/import/assign-hod', methods=['POST'])
@admin_only
def import_assign_hod():
    """Give a semester's unassigned timetables to an HOD."""
    from .import_data import assign_term_to_hod
    hod_id = request.form.get('hod_id', type=int)
    done = assign_term_to_hod(db.get_db(), request.form.get('term', ''), hod_id)
    if done:
        term, count = done
        what = f"{term['branch']} semester {term['semester']}, {term['academic_year']}"
        audit('hod_term_assign', 'user', hod_id, f'{what}: {count} timetables')
        flash(f'Assigned {count} timetables of {what} to the HOD.', 'success')
    else:
        flash('Choose an HOD for a semester that is still unassigned.', 'error')
    return redirect(url_for('admin.import_excel'))


@bp.route('/import/<int:import_id>/delete/request', methods=['POST'])
@admin_only
def import_delete_request(import_id):
    """Step 1: e-mail a one-time code to the deletion-approval address (HOD/Dean office)."""
    from .import_data import timetable_import_blockers
    row, bounce = _completed_import_or_redirect(import_id)
    if bounce:
        return bounce
    blockers = timetable_import_blockers(db.get_db(), row['semester'], row['academic_year'])
    if blockers:
        flash('This import cannot be deleted because it is in use: ' +
              ', '.join(f'{n} {label}' for label, n in blockers) + '.', 'error')
        return redirect(url_for('admin.import_excel'))
    recipients = _delete_otp_recipients()
    if not recipients:
        flash('Deletion is disabled: set DELETE_OTP_EMAIL in the environment '
              '(the address that receives the confirmation code).', 'error')
        return redirect(url_for('admin.import_excel'))
    admin = current_user()
    purpose = _import_delete_purpose(import_id)
    try:
        code = verification.issue(admin['id'], purpose, ', '.join(recipients))
    except verification.Cooldown as c:
        flash(f'A code was just sent. Wait {c.seconds}s before requesting another.', 'error')
        return redirect(url_for('admin.import_delete_confirm', import_id=import_id))
    files = [r['filename'] for r in db.query(
        'SELECT filename FROM timetable_imports WHERE semester=? AND academic_year=?',
        (row['semester'], row['academic_year']))]
    subject, text, html = mailer.delete_import_code_email(
        code, row['semester'], row['academic_year'], files,
        admin['email'] or admin['username'], verification.CODE_TTL_SECONDS // 60)
    if not all([mailer.send_email(r, subject, text, html) for r in recipients]):
        verification.discard(admin['id'], purpose)
        flash('Could not send the confirmation code. Check the mail settings and try again.',
              'error')
        return redirect(url_for('admin.import_excel'))
    audit('admin.import_delete_requested', 'timetable_imports', import_id,
          f"Deletion code sent for semester {row['semester']}, {row['academic_year']}")
    flash('A confirmation code was sent to the deletion-approval e-mail.', 'success')
    return redirect(url_for('admin.import_delete_confirm', import_id=import_id))


@bp.route('/import/<int:import_id>/delete', methods=['GET', 'POST'])
@admin_only
def import_delete_confirm(import_id):
    """Step 2: enter the code; only a correct one deletes the imported data."""
    from .import_data import (delete_timetable_import, list_timetable_imports,
                              timetable_import_scope_counts)
    row, bounce = _completed_import_or_redirect(import_id)
    if bounce:
        return bounce
    admin = current_user()
    purpose = _import_delete_purpose(import_id)
    conn = db.get_db()
    if request.method == 'GET':
        pending = verification.pending(admin['id'], purpose)
        if not pending:
            flash('Request a confirmation code first.', 'error')
            return redirect(url_for('admin.import_excel'))
        masked = ', '.join(_mask_email(e.strip()) for e in pending['email'].split(','))
        files = [i for i in list_timetable_imports(conn)
                 if (i['semester'], i['academic_year']) == (row['semester'], row['academic_year'])]
        counts = timetable_import_scope_counts(conn, row['semester'], row['academic_year'])
        return render_template('admin_import_delete.html', user=admin, row=row, files=files,
                               counts=counts, masked=masked)

    if not verification.check(admin['id'], purpose, request.form.get('code')):
        audit('admin.import_delete_failed', 'timetable_imports', import_id,
              'Wrong or expired code')
        flash('Wrong or expired code. Request a new code and try again.', 'error')
        return redirect(url_for('admin.import_excel'))
    try:
        removed = delete_timetable_import(conn, row['semester'], row['academic_year'])
        conn.commit()
    except ValueError as exc:                 # became in use after the code was issued
        conn.rollback()
        flash(f'{exc}.', 'error')
        return redirect(url_for('admin.import_excel'))
    except Exception as exc:
        current_app.logger.exception('Deleting imported timetable data failed')
        try:
            conn.rollback()
        except Exception:
            pass
        flash(f'Deletion failed and was rolled back: {exc}', 'error')
        return redirect(url_for('admin.import_excel'))
    audit('admin.import_deleted', 'timetable_imports', import_id,
          f"Deleted imported data for semester {row['semester']}, {row['academic_year']}: "
          f"{removed['timetables']} timetables, {removed['sessions']} sessions, "
          f"{removed['enrollments']} enrollments, {removed['accounts']} accounts")
    flash(f"Imported data for Semester {row['semester']}, {row['academic_year']} was "
          f"permanently deleted ({removed['timetables']} timetables, {removed['sessions']} "
          f"class sessions, {removed['accounts']} student/teacher accounts). "
          "You can import a corrected file now.", 'success')
    return redirect(url_for('admin.import_excel'))


# --------------------------------------------------------------------------- #
# Second-faculty import (Admin only) — requires official source workbooks
# --------------------------------------------------------------------------- #
@bp.route('/second-faculty/import', methods=['GET', 'POST'])
@role_required('admin')
def second_faculty_import():
    """Safe import workflow. Official CSE_III_Sem_Second_Faculty_Import.xlsx
    (and Individual Workload.xlsx) were not supplied with the project ZIP, so
    the endpoint validates structure when a file is uploaded but does not invent
    assignments. Preview + commit are supported once a valid workbook is provided.
    """
    ctx = {'result': None, 'problems': [], 'preview': None}
    if request.method == 'POST':
        upload = request.files.get('file')
        if not upload or not upload.filename:
            ctx['problems'] = ['Please choose an Excel workbook to upload.']
        elif not upload.filename.lower().endswith(('.xlsx', '.xlsm')):
            ctx['problems'] = ['Only .xlsx / .xlsm workbooks are accepted.']
        else:
            # Staging batch record only — no invented mappings.
            import hashlib
            raw = upload.read()
            fingerprint = hashlib.sha256(raw).hexdigest()[:32]
            db.execute(
                """INSERT INTO second_faculty_import_batches
                   (filename, fingerprint, status, total_rows, imported_by, detail_json)
                   VALUES (?,?,?,?,?,?)""",
                (upload.filename, fingerprint, 'preview', 0,
                 current_user()['id'],
                 '{"note":"Official source workbooks (Individual Workload.xlsx, '
                 'CSE_III_Sem_Second_Faculty_Import.xlsx) were not present in the '
                 'supplied project. Upload a validated workbook to preview rows. '
                 'No assignments are invented."}'))
            audit('second_faculty.import_preview', 'second_faculty_import_batches',
                  None, f'Uploaded {upload.filename} for preview (no commit without validation)')
            ctx['result'] = {
                'message': ('File received and a preview batch was recorded. '
                            'Because the official second-faculty mapping workbook was not '
                            'included with the project, no assignments were created. '
                            'Supply CSE_III_Sem_Second_Faculty_Import.xlsx (or an equivalent '
                            'validated workbook with confirmed employee IDs and session keys) '
                            'to complete the import.'),
                'fingerprint': fingerprint,
            }
    return render_template('admin_second_faculty_import.html', **ctx)


def _agg_branches_sql():
    """Portable branch-ID aggregation for SQLite vs PostgreSQL."""
    if db.using_postgres():
        return "STRING_AGG(b.id::text, ', ')"
    return "GROUP_CONCAT(b.id)"


@bp.route('/accounts/hod-dean')
@role_required('admin')
def hod_dean_accounts():
    return _hod_dean_page()


def _admin_department_options():
    """Keep distinct edit values even when two HODs share a public code."""
    from .department_years import describe
    rows = describe(db.query('SELECT id, code FROM branches ORDER BY code'))
    for row in rows:
        row['value'] = row['code'] if row['storage'] == row['code'] else f"#{row['id']}"
        years = ', '.join(map(str, row['years']))
        row['label'] = row['code'] + (f' · Years {years}' if years else '')
    return rows


def _hod_dean_page(preview=None):
    from flask import session as _session
    agg = _agg_branches_sql()
    hods = db.query(
        f"""SELECT u.id, u.username, u.emp_code, u.name, u.email, u.is_active,
                  u.email_verified, u.onboarding_complete, u.must_change_password, u.designation,
                  {agg} AS branches
           FROM users u
           LEFT JOIN user_department_scopes uds ON uds.user_id=u.id
           LEFT JOIN branches b ON b.id=uds.branch_id
           WHERE u.role='hod'
           GROUP BY u.id, u.username, u.emp_code, u.name, u.email, u.is_active,
                    u.email_verified, u.onboarding_complete, u.must_change_password, u.designation
           ORDER BY u.name""")
    deans = db.query(
        f"""SELECT u.id, u.username, u.emp_code, u.name, u.email, u.is_active,
                  u.email_verified, u.onboarding_complete, u.designation,
                  u.school_code, u.school_name, {agg} AS branches
           FROM users u
           LEFT JOIN user_department_scopes uds ON uds.user_id=u.id
           LEFT JOIN branches b ON b.id=uds.branch_id
           WHERE u.role='dean'
           GROUP BY u.id, u.username, u.emp_code, u.name, u.email, u.is_active,
                    u.email_verified, u.onboarding_complete, u.designation,
                    u.school_code, u.school_name
           ORDER BY u.name""")
    options = _admin_department_options()
    by_id = {b['id']: b for b in options}

    def account(row):
        assigned = [by_id[int(i)] for i in (row['branches'] or '').split(',') if i.strip()]
        return {**dict(row), 'branches': ', '.join(b['code'] for b in assigned),
                'edit_codes': ', '.join(b['value'] for b in assigned)}

    hods = [account(row) for row in hods]
    deans = [account(row) for row in deans]
    allocations = []
    try:
        allocations = db.query(
            """SELECT ha.id, ha.hod_user_id, u.name AS hod_name, u.emp_code,
                      ay.name AS academic_year, b.code AS branch_code,
                      s.number AS semester_number, t.code AS timetable_code
               FROM hod_allocations ha
               JOIN users u ON u.id = ha.hod_user_id
               JOIN academic_years ay ON ay.id = ha.academic_year_id
               JOIN department_labels b ON b.id = ha.branch_id
               JOIN semesters s ON s.id = ha.semester_id
               JOIN timetables t ON t.id = ha.timetable_id
               ORDER BY u.name, ay.name, b.code, s.number, t.code""")
    except Exception:
        pass
    # One group per HOD, with their allocations folded into
    # (year, department, semester) blocks listing all timetables - much
    # shorter than one row per timetable, and easy to search.
    alloc_groups, _by_hod = [], {}
    for a in allocations:
        g = _by_hod.get(a['hod_user_id'])
        if g is None:
            g = {'name': a['hod_name'], 'emp': a['emp_code'], 'total': 0,
                 'blocks': [], '_idx': {}}
            _by_hod[a['hod_user_id']] = g
            alloc_groups.append(g)
        key = (a['academic_year'], a['branch_code'], a['semester_number'])
        blk = g['_idx'].get(key)
        if blk is None:
            blk = {'year': key[0], 'branch': key[1], 'sem': key[2], 'timetables': []}
            g['_idx'][key] = blk
            g['blocks'].append(blk)
        blk['timetables'].append(a['timetable_code'])
        g['total'] += 1
    for g in alloc_groups:
        g['search'] = ' '.join(
            [str(g['name'] or ''), str(g['emp'] or '')] +
            [f"{b['year']} {b['branch']} sem {b['sem']} {' '.join(map(str, b['timetables']))}"
             for b in g['blocks']]).lower()
    dean_hods = []
    try:
        dean_hods = db.query(
            """SELECT dha.id, d.name AS dean_name, d.emp_code AS dean_emp,
                      h.name AS hod_name, h.emp_code AS hod_emp
               FROM dean_hod_assignments dha
               JOIN users d ON d.id = dha.dean_user_id
               JOIN users h ON h.id = dha.hod_user_id
               ORDER BY d.name, h.name""")
    except Exception:
        pass
    import_creds = _session.pop('hod_dean_import_creds', None)
    return render_template(
        'admin_hod_dean.html',
        hods=hods, deans=deans, allocations=allocations, alloc_groups=alloc_groups,
        codes=[b['value'] for b in options],
        code_labels={b['value']: b['label'] for b in options},
        dean_hods=dean_hods,
        import_creds=import_creds, preview=preview)


@bp.route('/accounts/hod-dean/template.csv')
@role_required('admin')
def hod_dean_template():
    """Downloadable CSV template — no passwords, no invented accounts."""
    csv_body = (
        'role,employee_id,full_name,official_email,designation,school_code,school_name,active\n'
        'dean,EMP002,Example Dean Name,dean.example@college.edu,Dean,SOC,School of Computing,1\n'
    )
    return Response(csv_body, mimetype='text/csv',
                    headers={'Content-Disposition':
                             'attachment; filename=dean_import_template.csv'})


@bp.route('/accounts/hod-dean/import', methods=['POST'])
@role_required('admin')
def hod_dean_import():
    """Admin imports Dean accounts only; each Dean imports their own HODs."""
    branches = {r['code'].upper(): r['id'] for r in db.query('SELECT id, code FROM branches')}
    return run_account_import('dean', branches, url_for('admin.hod_dean_accounts'),
                              'hod_dean_import_creds', preview_page=_hod_dean_page)


@bp.route('/accounts/hod-dean/add-dean', methods=['POST'])
@role_required('admin')
def hod_dean_add_one():
    """Add one Dean from a form. It becomes a one-row CSV and goes through the same
    checks, temporary password and e-mail as the CSV import, so the rules cannot differ."""
    import csv
    import io
    back = url_for('admin.hod_dean_accounts') + '#import'
    fields = {k: (request.form.get(k) or '').strip()
              for k in ('employee_id', 'full_name', 'official_email', 'designation',
                        'school_code', 'school_name')}
    fields['designation'] = fields['designation'] or 'Dean'
    if not all(fields[k] for k in ('employee_id', 'full_name', 'official_email',
                                   'school_code', 'school_name')):
        flash('Fill in employee ID, name, official email, school code and school name.', 'error')
        return redirect(back)
    if any(any(c in v for c in '\r\n') for v in fields.values()):
        flash('Fields must be on one line.', 'error')
        return redirect(back)
    out = io.StringIO()
    writer = csv.writer(out, lineterminator='\n')
    writer.writerow(['role', 'employee_id', 'full_name', 'official_email', 'designation',
                     'school_code', 'school_name', 'active'])
    writer.writerow(['dean', fields['employee_id'], fields['full_name'], fields['official_email'],
                     fields['designation'], fields['school_code'], fields['school_name'], '1'])
    branches = {r['code'].upper(): r['id'] for r in db.query('SELECT id, code FROM branches')}
    return run_account_import('dean', branches, back, 'hod_dean_import_creds',
                              preview_page=_hod_dean_page, csv_text=out.getvalue())


def run_account_import(want_role, branches, back, creds_key, preview_page=None, after_create=None,
                       school=None, csv_text=None, reuse_existing=None):
    """Secure CSV import for accounts of one role, limited to ``branches``.

    Admin -> Dean: the CSV carries ``school_code`` + ``school_name`` (no departments).
    Dean -> HOD (``school`` = {'code','name','dean_id'}): any department code may be
    given; a department that does not exist yet is created under the Dean's school and
    added to the Dean's scope.  Legacy CSVs with ``department_codes`` for a Dean still work.

    ``reuse_existing(emp_code)`` (optional) returns the id of an existing account that
    the caller may re-link instead of rejecting the row as a duplicate (a HOD the Dean
    removed earlier); that account is reactivated and ``after_create`` re-links it.

    Validate all rows first, then write accounts + department scopes in one
    transaction. Temporary passwords are generated per account, stored only as
    hashes, and shown once to the admin (never logged or written to CSV).
    """
    import csv
    import io
    import secrets as _secrets
    from flask import session as _session
    from . import department_years

    mode = request.form.get('mode') if preview_page else None
    confirmed_text = csv_text or request.form.get('csv_text')   # sent back by the preview
    if confirmed_text:
        raw = confirmed_text.encode('utf-8')
    else:
        f = request.files.get('csv_file')
        if not f or not f.filename:
            flash('Please choose a CSV file.', 'error')
            return redirect(back)
        if not f.filename.lower().endswith('.csv'):
            flash('Only .csv files are accepted.', 'error')
            return redirect(back)
        raw = f.read()
    if len(raw) > 512 * 1024:
        flash('CSV file is too large (max 512 KB).', 'error')
        return redirect(back)
    try:
        text_data = raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        flash('CSV must be UTF-8 encoded.', 'error')
        return redirect(back)

    reader = csv.DictReader(io.StringIO(text_data))
    import re as _re
    headers = {h.strip().lower() for h in (reader.fieldnames or [])}
    school_mode = want_role == 'dean' and {'school_code', 'school_name'} <= headers
    required = {'employee_id', 'full_name', 'official_email', 'designation', 'active'}
    required |= {'school_code', 'school_name'} if school_mode else {'department_codes'}
    if not reader.fieldnames or not required.issubset(headers):
        flash('CSV headers must include: ' + ', '.join(sorted(required)), 'error')
        return redirect(back)

    field_map = {h.strip().lower(): h for h in reader.fieldnames}

    def cell(row, key):
        col = field_map.get(key)
        return (row.get(col) or '').strip() if col else ''

    all_branches = {}
    if school:
        for b in db.query('SELECT id, code, school_code FROM branches'):
            all_branches[b['code'].upper()] = b
    school_names = {r['school_code']: r['school_name'] for r in db.query(
        'SELECT DISTINCT school_code, school_name FROM users WHERE school_code IS NOT NULL')}

    def claimed_by_other_dean(branch_id):
        did = school['dean_id']
        return bool(db.query(
            """SELECT 1 FROM user_department_scopes s JOIN users u ON u.id=s.user_id
               WHERE s.branch_id=? AND u.role='dean' AND u.id<>?
               UNION SELECT 1 FROM hod_allocations ha
                 JOIN dean_hod_assignments d ON d.hod_user_id=ha.hod_user_id
               WHERE ha.branch_id=? AND d.dean_user_id<>?
               UNION SELECT 1 FROM user_department_scopes s
                 JOIN dean_hod_assignments d ON d.hod_user_id=s.user_id
               WHERE s.branch_id=? AND d.dean_user_id<>?""",
            (branch_id, did, branch_id, did, branch_id, did), one=True))

    identities = {}
    email_owners = {}
    for account in db.query("SELECT id, role, username, emp_code, email, is_active FROM users"):
        for value in (account['username'], account['emp_code']):
            if value:
                identities.setdefault(value.strip().upper(), {})[account['id']] = account
        if account['email']:
            email_owners.setdefault(account['email'].strip().lower(), set()).add(account['id'])

    rows_in = list(reader)
    if len(rows_in) > 200:
        flash('Too many rows (max 200 per import).', 'error')
        return redirect(back)

    errors = []
    valid = []
    seen_emp = set()
    seen_email = set()

    for i, row in enumerate(rows_in, start=2):
        if not any((v or '').strip() for v in row.values() if isinstance(v, str)):
            continue                              # a fully blank line is not a row
        role = (cell(row, 'role').lower() if 'role' in field_map else '') or want_role
        emp = cell(row, 'employee_id').upper()
        name = cell(row, 'full_name')
        email = cell(row, 'official_email').lower()
        designation = cell(row, 'designation')
        dept_raw = cell(row, 'department_codes')
        active_raw = cell(row, 'active')

        if role != want_role:
            errors.append(f'Row {i}: only {want_role} accounts can be imported here')
            continue
        if not emp or len(emp) > 40:
            errors.append(f'Row {i}: invalid employee_id')
            continue
        if emp in seen_emp:
            errors.append(f'Row {i}: duplicate employee_id in file ({emp})')
            continue
        reuse_id = None
        teacher_id = None
        matches = identities.get(emp, {})
        if matches:
            reuse_id = reuse_existing(emp) if reuse_existing else None
            if not reuse_id and role in ('hod', 'dean') and len(matches) == 1:
                faculty = next(iter(matches.values()))
                if (faculty['role'] == 'teacher' and faculty['is_active']
                        and (faculty['emp_code'] or '').strip().upper() == emp):
                    # An HOD's email may differ from the class email on the faculty account.
                    address = (faculty['email'] or '').strip().lower()
                    if role == 'dean' and address and address != email:
                        errors.append(f'Row {i}: use the official email on the faculty account ({emp})')
                        continue
                    teacher_id = faculty['id']
            if not reuse_id and not teacher_id:
                hint = (' Ask the administrator to check the existing account before importing again.'
                        if reuse_existing else '')
                errors.append(f'Row {i}: employee_id/username already exists ({emp}){hint}')
                continue
        if not name or len(name) > 120:
            errors.append(f'Row {i}: invalid full_name')
            continue
        if not email or '@' not in email or len(email) > 120:
            errors.append(f'Row {i}: invalid official_email')
            continue
        if email in seen_email or (not reuse_id and email_owners.get(email, set()) - {teacher_id}):
            errors.append(f'Row {i}: email already used ({email})')
            continue
        if active_raw not in ('0', '1', 'true', 'false', 'yes', 'no', ''):
            errors.append(f'Row {i}: active must be 0 or 1')
            continue
        is_active = 1 if active_raw in ('1', 'true', 'yes', '') else 0
        dept_codes = [c.strip().upper() for c in dept_raw.replace(',', '|').split('|') if c.strip()]
        try:
            years_by = department_years.parse_by_code(cell(row, 'allowed_years'), dept_codes)
            years = any(years_by.values())
        except ValueError as exc:
            errors.append(f'Row {i}: {exc}')
            continue
        if years and (not school or reuse_id):
            errors.append(f'Row {i}: assign years to existing HODs through My HODs.')
            continue
        dept_names = {}
        item_school_code = item_school_name = None
        if school_mode:
            item_school_code = cell(row, 'school_code').upper()
            item_school_name = cell(row, 'school_name')
            if not _re.fullmatch(r'[A-Z0-9_-]{2,20}', item_school_code):
                errors.append(f'Row {i}: invalid school_code (2-20 letters, digits, - or _)')
                continue
            if not item_school_name or len(item_school_name) > 120:
                errors.append(f'Row {i}: invalid school_name')
                continue
            known = school_names.get(item_school_code)
            if known is not None and known.lower() != item_school_name.lower():
                errors.append(f'Row {i}: school_code {item_school_code} is already used '
                              f'for "{known}"')
                continue
            school_names[item_school_code] = item_school_name
            dept_codes = []                      # departments come later, from the Dean's HOD import
        else:
            if not dept_codes:
                errors.append(f'Row {i}: at least one department_code required')
                continue
            if school:
                item_school_code, item_school_name = school['code'], school['name']
                names = [n.strip() for n in cell(row, 'department_names').split('|')]
                if len(names) == len(dept_codes):
                    dept_names = {c: n for c, n in zip(dept_codes, names) if n}
                bad = []
                my_school_name = school['name']
                for c in dept_codes:
                    if years_by.get(c):
                        if not _re.fullmatch(r'[A-Z0-9][A-Z0-9&_().\-]{0,29}', c):
                            bad.append(f'{c} (not a valid department code)')
                        continue
                    if c in branches:
                        continue
                    b = all_branches.get(c)
                    if b is None:
                        if not _re.fullmatch(r'[A-Z0-9][A-Z0-9&_().\-]{0,29}', c):
                            bad.append(f'{c} (not a valid department code)')
                    elif b['school_code'] and b['school_code'] != school['code']:
                        owner = school_names.get(b['school_code']) or b['school_code']
                        bad.append(f'{c} (it belongs to {owner}, not to {my_school_name})')
                    elif claimed_by_other_dean(b['id']):
                        bad.append(f'{c} (it is already assigned to another Dean)')
                if bad:
                    errors.append(f'Row {i}: these departments cannot be used: ' + '; '.join(bad))
                    continue
            else:
                unknown = [c for c in dept_codes if c not in branches]
                if unknown:
                    errors.append(f'Row {i}: unknown or not allowed department codes: '
                                  f'{", ".join(unknown)}')
                    continue

        seen_emp.add(emp)
        seen_email.add(email)
        valid.append({
            'role': role, 'emp': emp, 'name': name, 'email': email,
            'designation': (designation[:80] if designation else None),
            'dept_codes': dept_codes, 'is_active': is_active,
            'school_code': item_school_code, 'school_name': item_school_name,
            'dept_names': dept_names, 'years': years, 'years_by': years_by, 'reuse_id': reuse_id, 'teacher_id': teacher_id,
        })

    if mode == 'preview':           # same checks as the import; nothing is saved
        problems = {}
        for e in errors:
            label, _, message = e.partition(': ')
            problems[int(label.split()[1])] = message
        rows = [{'row': i, 'error': problems.get(i), 'role': want_role,
                 **{k: cell(row, k) for k in (
                     'employee_id', 'full_name', 'official_email', 'designation',
                     'department_codes', 'school_code', 'school_name', 'active')}}
                for i, row in enumerate(rows_in, start=2)]
        return preview_page(preview={
            'rows': rows, 'ready': len(valid), 'rejected': len(errors),
            'csv_text': text_data})

    if not valid:
        flash('Import rejected. ' + '; '.join(errors[:8]), 'error')
        return redirect(back)

    def assign_departments(uid, item):
        for idx, code in enumerate(item['dept_codes']):
            bid = branches.get(code)
            if school:
                if item['years_by'].get(code):
                    bid = department_years.reserve(conn, code, item['dept_names'].get(code),
                                                   school, uid, item['years_by'][code])
                elif bid is None:
                    found = conn.execute('SELECT id FROM branches WHERE code=?',
                                         (code,)).fetchone()
                    bid = found['id'] if found else db.insert_id(
                        'INSERT INTO branches(code, name, school_code) VALUES(?,?,?)',
                        (code, item['dept_names'].get(code) or code, school['code']))
                    if not bid:
                        bid = conn.execute('SELECT id FROM branches WHERE code=?',
                                           (code,)).fetchone()['id']
                conn.execute('UPDATE branches SET school_code=? '
                             'WHERE id=? AND school_code IS NULL', (school['code'], bid))
                # The department joins the Dean's own scope, so every Dean page sees it.
                conn.execute(
                    """INSERT INTO user_department_scopes(user_id, branch_id, is_primary)
                       VALUES(?,?,0) ON CONFLICT(user_id, branch_id) DO NOTHING""",
                    (school['dean_id'], bid))
            if conn.execute('SELECT 1 FROM department_years WHERE branch_id=? AND (hod_id IS NULL OR hod_id<>?)',
                            (bid, uid)).fetchone():
                raise ValueError(f'{code} already has year assignments. Choose unassigned years.')
            conn.execute(
                """INSERT INTO user_department_scopes(user_id, branch_id, is_primary)
                   VALUES(?,?,?) ON CONFLICT(user_id, branch_id) DO NOTHING""",
                (uid, bid, int(idx == 0 and not item.get('reuse_id'))))

    created = []
    relinked = []
    conn = db.get_db()
    try:
        from .semester_lifecycle import lock_lifecycle
        lock_lifecycle(conn)
        for item in valid:
            if item.get('reuse_id'):
                # A HOD this Dean removed earlier: switch the same account back on and
                # re-link it.  Password and history are kept; no new credentials.
                uid = item['reuse_id']
                conn.execute("UPDATE users SET is_active=1 WHERE id=? AND role='hod'", (uid,))
                assign_departments(uid, item)
                if after_create:
                    after_create(conn, uid)
                relinked.append(item['emp'])
                continue
            temp_pw = _secrets.token_urlsafe(12)
            pw_hash = hash_password(temp_pw)
            # HOD and Dean logins use emp_code. Leave the globally unique teacher username intact.
            username = f"{item['role']}:faculty:{item['teacher_id']}" if item['teacher_id'] else item['emp']
            # Portable insert: SQLite lastrowid / Postgres RETURNING via db.insert_id.
            # Does not commit — we commit once after all rows succeed.
            uid = db.insert_id(
                """INSERT INTO users(role, username, emp_code, name, email,
                   password_hash, is_active, must_change_password, designation,
                   school_code, school_name, email_verified, onboarding_complete)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,0,0)""",
                (item['role'], username, item['emp'], item['name'],
                 item['email'], pw_hash, item['is_active'], 1,
                 item['designation'], item['school_code'], item['school_name']))
            if not uid:
                row = conn.execute(
                    "SELECT id FROM users WHERE username=?", (username,)).fetchone()
                uid = row['id'] if row else None
            if not uid:
                raise RuntimeError(f"Failed to obtain user id for {item['emp']}")
            assign_departments(uid, item)
            if after_create:
                after_create(conn, uid)
            created.append({
                'role': item['role'], 'employee_id': item['emp'],
                'name': item['name'], 'email': item['email'],
                'temp_password': temp_pw,
            })
        conn.commit()
        for c in created:
            audit('admin.hod_dean_create', 'users', None,
                  f"Created {c['role']} {c['employee_id']}")
        for emp in relinked:
            audit('dean.hod_readded', 'users', None, f'Re-added removed HOD {emp}')
    except Exception as exc:
        try:
            conn.rollback()
        except Exception:
            pass
        flash(f'Import failed and was rolled back: {exc}', 'error')
        return redirect(back)

    # Use one authenticated connection per import, with one private message per account.
    base = (os.environ.get('APP_BASE_URL') or '').rstrip('/')
    with mailer.import_sender() as send:
        for c in created:
            if not current_app.testing and not mailer.is_configured():
                # Never print new account passwords to the development mail console.
                c['emailed'] = False
                continue
            endpoint = 'auth.dean_login' if c['role'] == 'dean' else 'auth.hod_login'
            login_url = email_url(base, endpoint) if base else url_for(endpoint, _external=True)
            message = mailer.credentials_email(
                c['role'], c['employee_id'], c['name'], c['temp_password'], login_url)
            c['emailed'] = send(c['email'], *message)
    sent = [c for c in created if c['emailed']]
    failed = [c for c in created if not c['emailed']]

    summary = f'Created {len(created)} account(s). Mail server accepted {len(sent)} message(s).'
    if sent:
        summary += ' If missing, check Junk Email or ask IT to check quarantine and message trace.'
    if relinked:
        summary = (f'Re-added {len(relinked)} previously removed HOD(s): '
                   f'{", ".join(relinked)} (they sign in with their existing password). ') + \
            (summary if created else '')
    if failed:
        summary += f' {len(failed)} e-mail(s) could not be sent - see the list below.'
    if errors:
        summary += f' {len(errors)} row(s) rejected: ' + '; '.join(errors[:5])
    flash(summary, 'success' if not failed else 'error')
    # Keep the one-time fallback only for messages without SMTP acceptance.
    _session[creds_key] = [
        {k: v for k, v in c.items() if k != 'emailed'} for c in failed]
    return redirect(back)


def prepare_hod_invitation(conn, uid):
    """Rotate only a pending HOD's temporary password inside the edit transaction."""
    import secrets
    row = conn.execute("SELECT id FROM users WHERE id=? AND role='hod' AND is_active=1 "
                       "AND onboarding_complete=0 AND must_change_password=1", (uid,)).fetchone()
    if not row:
        return None
    password = secrets.token_urlsafe(12)
    changed = conn.execute(
        "UPDATE users SET password_hash=? WHERE id=? AND role='hod' AND is_active=1 "
        "AND onboarding_complete=0 AND must_change_password=1",
        (hash_password(password), uid))
    if changed.rowcount != 1:
        return None
    conn.execute("DELETE FROM email_codes WHERE user_id=? AND purpose='reset_password'", (uid,))
    return password


def send_hod_invitation(uid, email, emp, name, password):
    """Send after commit. Never put credentials into a flash, log or session."""
    sent = False
    if current_app.testing or mailer.is_configured():
        base = (os.environ.get('APP_BASE_URL') or '').rstrip('/')
        link = email_url(base, 'auth.hod_login') if base else url_for('auth.hod_login', _external=True)
        sent = mailer.send_email(email, *mailer.credentials_email('hod', emp, name, password, link))
    audit('hod.invitation_reissued', 'users', uid, 'Mail accepted' if sent else 'Mail failed')
    if sent:
        flash('The mail server accepted the new temporary password for the HOD. '
              'The old temporary password no longer works.', 'success')
    else:
        flash('HOD saved, but the new temporary password could not be sent. '
              'The old password is invalid. Check mail settings, then use Edit → Resend login details.', 'error')


def update_hod_details(uid, form, allowed, back):
    """Save the edited details of one HOD (used by the Dean and the Admin pop-up).

    `allowed` is {DEPT_CODE: branch_id}: the departments the person editing may
    give or take away.  Departments outside it are never touched.
    """
    from .photos import change_email_in_transaction
    hod = db.query("SELECT id, name, emp_code, username, email FROM users "
                   "WHERE id=? AND role='hod'", (uid,), one=True)
    if not hod:
        abort(404)
    emp = (form.get('employee_id') or '').strip()
    name = (form.get('full_name') or '').strip()
    email = (form.get('official_email') or '').strip().lower()
    designation = (form.get('designation') or '').strip()
    chosen = {c.strip().upper() for c in form.getlist('department_codes') if c.strip()}
    chosen &= set(allowed)

    def fail(message):
        flash(message, 'error')
        return redirect(back)

    if not emp or not name:
        return fail('Employee ID and name are required. Nothing was changed.')
    if not mailer.clean_email(email):
        return fail('Enter a valid official email. Nothing was changed.')
    matches = db.query("""SELECT id, role, emp_code FROM users WHERE id<>?
                          AND (UPPER(TRIM(emp_code))=UPPER(?) OR UPPER(TRIM(username))=UPPER(?))""",
                       (uid, emp, emp))
    teacher_id = None
    if matches:
        if (len(matches) != 1 or matches[0]['role'] != 'teacher'
                or (matches[0]['emp_code'] or '').strip().upper() != emp.upper()
                or (hod['emp_code'] or '').strip().upper() != emp.upper()):
            return fail('Another account already uses that Employee ID. Nothing was changed.')
        teacher_id = matches[0]['id']
    if db.query('SELECT 1 FROM users WHERE id<>? AND id<>? AND LOWER(TRIM(email))=?',
                (uid, teacher_id or uid, email), one=True):
        return fail('Another account already uses that email. Nothing was changed.')

    current = {r['branch_id'] for r in db.query(
        'SELECT branch_id FROM user_department_scopes WHERE user_id=?', (uid,))}
    allowed_ids = set(allowed.values())
    wanted = {allowed[c] for c in chosen}
    to_remove = (current & allowed_ids) - wanted
    to_add = wanted - current
    if any(db.query('SELECT 1 FROM department_years WHERE branch_id=?', (bid,), one=True)
           for bid in to_remove | to_add):
        return fail('Use the study year settings for year-specific departments.')
    if not ((current - allowed_ids) | wanted):
        return fail('Tick at least one department. Nothing was changed.')
    for bid in to_remove:
        if db.query('SELECT 1 FROM hod_allocations WHERE hod_user_id=? AND branch_id=?',
                    (uid, bid), one=True):
            return fail('That HOD still has timetables in a department you unticked, '
                        'so it cannot be removed. Nothing was changed.')

    email_changed = email != (hod['email'] or '').strip().lower()
    conn = db.get_db()
    try:
        username = emp if (hod['username'] or '') == (hod['emp_code'] or '') else hod['username']
        conn.execute('UPDATE users SET emp_code=?, username=?, name=?, designation=? '
                     'WHERE id=?', (emp, username, name, designation, uid))
        password = None
        if email_changed or form.get('resend_login') == '1':
            password = prepare_hod_invitation(conn, uid)
        if email_changed:
            change_email_in_transaction(conn, uid, email)
        for bid in to_remove:
            conn.execute('DELETE FROM user_department_scopes WHERE user_id=? AND branch_id=?',
                         (uid, bid))
        for bid in to_add:
            conn.execute('INSERT INTO user_department_scopes(user_id, branch_id, is_primary) '
                         'VALUES(?,?,0) ON CONFLICT(user_id, branch_id) DO NOTHING', (uid, bid))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    audit('hod.details_edited', 'users', uid, 'Edited HOD details')
    if password:
        send_hod_invitation(uid, email, emp, name, password)
    elif form.get('resend_login') == '1' and not email_changed:
        flash('HOD saved. Only active HODs still using their initial password can receive a new one.', 'error')
    else:
        flash('HOD details saved.' + (' The new email must be verified by the HOD at next login.'
                                      if email_changed else ''), 'success')
    return redirect(back)


@bp.route('/accounts/hod-dean/<int:uid>/edit', methods=['POST'])
@role_required('admin')
def hod_dean_edit_hod(uid):
    allowed = {r['value'].upper(): r['id'] for r in _admin_department_options()}
    return update_hod_details(uid, request.form, allowed, url_for('admin.hod_dean_accounts'))


@bp.route('/accounts/hod-dean/<int:uid>/edit-dean', methods=['POST'])
@role_required('admin')
def hod_dean_edit_dean(uid):
    """Edit one Dean's details (the Admin pop-up).

    The school code and the Dean's departments are left alone; renaming the
    school renames it for every Dean of that school so the names stay in step.
    """
    import re
    back = url_for('admin.hod_dean_accounts') + '#deans'
    dean = db.query("SELECT id, name, emp_code, username, email, school_code FROM users "
                    "WHERE id=? AND role='dean'", (uid,), one=True)
    if not dean:
        abort(404)
    emp = (request.form.get('employee_id') or '').strip()
    name = (request.form.get('full_name') or '').strip()
    email = (request.form.get('official_email') or '').strip().lower()
    designation = (request.form.get('designation') or '').strip()
    school_name = (request.form.get('school_name') or '').strip()

    def fail(message):
        flash(message, 'error')
        return redirect(back)

    if not emp or not name:
        return fail('Employee ID and name are required. Nothing was changed.')
    if not re.match(r'^[^@\s]+@[^@\s]+\.[^@\s]+$', email):
        return fail('Enter a valid official email. Nothing was changed.')
    if dean['school_code'] and (not school_name or len(school_name) > 120):
        return fail('Enter the school name (up to 120 characters). Nothing was changed.')
    matches = db.query("""SELECT id, role, emp_code FROM users WHERE id<>?
                          AND (UPPER(TRIM(emp_code))=UPPER(?) OR UPPER(TRIM(username))=UPPER(?))""",
                       (uid, emp, emp))
    teacher_id = None
    if matches:
        # A Dean is existing faculty, so the same teacher account may share the Employee ID.
        if (len(matches) != 1 or matches[0]['role'] != 'teacher'
                or (matches[0]['emp_code'] or '').strip().upper() != emp.upper()
                or (dean['emp_code'] or '').strip().upper() != emp.upper()):
            return fail('Another account already uses that Employee ID. Nothing was changed.')
        teacher_id = matches[0]['id']
    if db.query('SELECT 1 FROM users WHERE id<>? AND id<>? AND LOWER(TRIM(email))=?',
                (uid, teacher_id or uid, email), one=True):
        return fail('Another account already uses that email. Nothing was changed.')

    email_changed = email != (dean['email'] or '').strip().lower()
    conn = db.get_db()
    try:
        username = emp if (dean['username'] or '') == (dean['emp_code'] or '') else dean['username']
        conn.execute('UPDATE users SET emp_code=?, username=?, name=?, email=?, designation=? '
                     'WHERE id=?', (emp, username, name, email, designation, uid))
        if email_changed:
            # Same effect as "Reset onboarding": the Dean verifies the new address again.
            conn.execute('UPDATE users SET email_verified=0, onboarding_complete=0 WHERE id=?',
                         (uid,))
        if dean['school_code']:
            conn.execute('UPDATE users SET school_name=? WHERE school_code=?',
                         (school_name, dean['school_code']))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    audit('dean.details_edited', 'users', uid, 'Edited Dean details')
    flash('Dean details saved.' + (' The new email must be verified by the Dean at next login.'
                                   if email_changed else ''), 'success')
    return redirect(back)


@bp.route('/accounts/hod-dean/<int:uid>/reset-onboarding', methods=['POST'])
@role_required('admin')
def hod_dean_reset_onboarding(uid):
    user = db.query(
        "SELECT id, role FROM users WHERE id=? AND role IN ('hod','dean')",
        (uid,), one=True)
    if not user:
        abort(404)
    db.execute(
        'UPDATE users SET onboarding_complete=0, email_verified=0 WHERE id=?',
        (uid,))
    audit('admin.reset_onboarding', 'users', uid,
          f"Reset onboarding for {user['role']}")
    flash('Onboarding reset. User must complete the wizard on next login.', 'success')
    return redirect(url_for('admin.hod_dean_accounts'))


@bp.route('/accounts/hod-dean/<int:uid>/toggle-active', methods=['POST'])
@role_required('admin')
def hod_dean_toggle_active(uid):
    user = db.query(
        "SELECT id, role, is_active FROM users WHERE id=? AND role IN ('hod','dean')",
        (uid,), one=True)
    if not user:
        abort(404)
    new_val = 0 if user['is_active'] else 1
    db.execute('UPDATE users SET is_active=? WHERE id=?', (new_val, uid))
    audit('admin.toggle_active', 'users', uid, f"is_active={new_val}")
    flash('Account status updated.', 'success')
    return redirect(url_for('admin.hod_dean_accounts'))


# --------------------------------------------------------------------------- #
# Permanent deletion of HOD / Dean accounts (e-mail OTP to DELETE_OTP_EMAIL)
# --------------------------------------------------------------------------- #
def _delete_otp_recipients():
    """Addresses that receive the deletion code (env DELETE_OTP_EMAIL, comma separated)."""
    raw = os.environ.get('DELETE_OTP_EMAIL') or ''
    return [e.strip() for e in raw.replace(';', ',').split(',') if '@' in e.strip()]


def _mask_email(addr):
    name, _, domain = addr.partition('@')
    return (name[:2] + '*' * max(len(name) - 2, 2)) + '@' + domain


def _hod_dean_or_404(uid):
    user = db.query(
        "SELECT id, role, username, emp_code, name, email FROM users "
        "WHERE id=? AND role IN ('hod','dean')", (uid,), one=True)
    if not user:
        abort(404)
    return user


def _delete_purpose(uid):
    return f'delete_account:{uid}'


def _form_delete_purpose(admin_id):
    return f'delete_forms:{admin_id}'


def _request_form_deletion(form_ids):
    """Issue an OTP for a set of live forms and return the next response."""
    ids = sorted({int(form_id) for form_id in form_ids})
    if not ids:
        flash('Select at least one active form to delete.', 'error')
        return redirect(url_for('admin.forms'))
    placeholders = ','.join('?' for _ in ids)
    live = db.query(
        f'SELECT id FROM feedback_forms WHERE is_deleted=0 AND id IN ({placeholders})',
        tuple(ids))
    ids = sorted(row['id'] for row in live)
    if not ids:
        flash('Select at least one active form to delete.', 'error')
        return redirect(url_for('admin.forms'))

    admin = current_user()
    recipients = _delete_otp_recipients()
    if not recipients:
        flash('Deletion is disabled: set DELETE_OTP_EMAIL in the environment '
              '(the address that receives the confirmation code).', 'error')
        return redirect(url_for('admin.forms'))
    purpose = _form_delete_purpose(admin['id'])
    try:
        code = verification.issue(admin['id'], purpose, ', '.join(recipients))
    except verification.Cooldown as c:
        flash(f'A code was just sent. Wait {c.seconds}s before requesting another.', 'error')
        return redirect(url_for('admin.form_delete_confirm'))
    session['pending_form_deletion_ids'] = ids
    subject, text, html = mailer.delete_forms_code_email(
        code, len(ids), admin['email'] or admin['username'],
        verification.CODE_TTL_SECONDS // 60)
    if not all(mailer.send_email(recipient, subject, text, html) for recipient in recipients):
        verification.discard(admin['id'], purpose)
        session.pop('pending_form_deletion_ids', None)
        flash('Could not send the confirmation code. Check the mail settings and try again.',
              'error')
        return redirect(url_for('admin.forms'))
    audit('admin.form_delete_requested', 'feedback_forms', None,
          f'Deletion code sent for {len(ids)} form(s)')
    flash('A confirmation code was sent to the deletion-approval e-mail.', 'success')
    return redirect(url_for('admin.form_delete_confirm'))


@bp.route('/accounts/hod-dean/<int:uid>/delete/request', methods=['POST'])
@role_required('admin')
def hod_dean_delete_request(uid):
    user = _hod_dean_or_404(uid)
    admin = current_user()
    recipients = _delete_otp_recipients()
    if not recipients:
        flash('Deletion is disabled: set DELETE_OTP_EMAIL in the environment '
              '(the address that receives the confirmation code).', 'error')
        return redirect(url_for('admin.hod_dean_accounts'))
    try:
        code = verification.issue(admin['id'], _delete_purpose(uid), ', '.join(recipients))
    except verification.Cooldown as c:
        flash(f'A code was just sent. Wait {c.seconds}s before requesting another.', 'error')
        return redirect(url_for('admin.hod_dean_delete_confirm', uid=uid))
    subject, text, html = mailer.delete_code_email(
        code, user['role'], user['emp_code'] or user['username'], user['name'],
        admin['email'] or admin['username'], verification.CODE_TTL_SECONDS // 60)
    ok = all([mailer.send_email(r, subject, text, html) for r in recipients])
    if not ok:
        verification.discard(admin['id'], _delete_purpose(uid))
        flash('Could not send the confirmation code. Check the mail settings and try again.',
              'error')
        return redirect(url_for('admin.hod_dean_accounts'))
    audit('admin.hod_dean_delete_requested', 'users', uid, 'Deletion code sent')
    flash('A confirmation code was sent to the deletion-approval e-mail.', 'success')
    return redirect(url_for('admin.hod_dean_delete_confirm', uid=uid))


def _delete_staff_account(conn, uid):
    """Caller verifies authority and owns the transaction."""
    report_access_detached = 0
    # Remove rows that only make sense for this account...
    for sql in (
        'DELETE FROM email_codes WHERE user_id=?',
        'DELETE FROM notifications WHERE user_id=?',
        'DELETE FROM user_department_scopes WHERE user_id=?',
        'DELETE FROM hod_allocations WHERE hod_user_id=?',
        'DELETE FROM dean_hod_assignments WHERE dean_user_id=? OR hod_user_id=?',
        'DELETE FROM dean_hod_exclusions WHERE dean_user_id=? OR hod_user_id=?',
        # this account's own tickets and its own status history have no meaning without it
        'DELETE FROM form_tickets WHERE hod_id=?',
        'DELETE FROM user_status_history WHERE user_id=?',
        # private question sets owned by this account (items first, so it
        # works whether or not the DB enforces ON DELETE CASCADE)
        'DELETE FROM question_set_items WHERE set_id IN '
        '(SELECT id FROM question_sets WHERE owner_user_id=?)',
        'DELETE FROM question_sets WHERE owner_user_id=?',
    ):
        conn.execute(sql, (uid,) * sql.count('?'))
    # Sign-in secrets of an account that no longer exists have no historical value
    # and must not outlive it (they would also block the delete via their FK).
    credentials = {}
    for table in ('student_backup_codes', 'student_authenticators'):
        credentials[table] = conn.execute(
            f'DELETE FROM {table} WHERE user_id=?', (uid,)).rowcount or 0
    # ...and keep history (forms, results, audit) but detach this person.
    for table, col in (
        ('feedback_forms', 'created_by'),
        ('result_publications', 'published_by'),
        ('result_publications', 'unpublished_by'),
        ('audit_log', 'actor_user_id'),
        ('feedback_requirements', 'created_by'),
        ('hod_allocations', 'created_by'),
        ('dean_hod_assignments', 'created_by'),
        ('allocation_history', 'actor_user_id'),
        ('improvement_actions', 'owner_user_id'),
        ('improvement_actions', 'created_by'),
        ('improvement_action_log', 'actor_user_id'),
        ('second_faculty_import_batches', 'imported_by'),
        ('employee_photos', 'uploaded_by'),
        ('teacher_subject_settings', 'updated_by'),
        ('lab_faculty_assignments', 'created_by'),
        # Keeps the department's on/off setting; only the "changed by" link goes.
        # Who toggled it stays in the audit log (actor_label) of that action.
        ('teacher_pending_access', 'changed_by'),
        ('teacher_report_access', 'changed_by'),
        # archiving / restoring a semester, imports, ticket reviews, replacements, status changes
        ('semester_lifecycle', 'archived_by'),
        ('semester_lifecycle', 'restored_by'),
        ('historical_scores', 'imported_by'),
        ('historical_faculty_scores', 'imported_by'),
        ('form_tickets', 'reviewed_by'),
        ('class_replacements', 'changed_by'),
        ('class_replacements', 'ended_by'),
        ('user_status_history', 'changed_by'),
    ):
        cur = conn.execute(f'UPDATE {table} SET {col}=NULL WHERE {col}=?', (uid,))
        if table == 'teacher_report_access':
            report_access_detached = cur.rowcount or 0
    conn.execute("DELETE FROM users WHERE id=? AND role IN ('hod','dean')", (uid,))
    return credentials, report_access_detached


@bp.route('/accounts/hod-dean/<int:uid>/delete', methods=['GET', 'POST'])
@role_required('admin')
def hod_dean_delete_confirm(uid):
    user = _hod_dean_or_404(uid)
    admin = current_user()
    purpose = _delete_purpose(uid)
    pending = verification.pending(admin['id'], purpose)
    if request.method == 'GET':
        if not pending:
            flash('Request a confirmation code first.', 'error')
            return redirect(url_for('admin.hod_dean_accounts'))
        masked = ', '.join(_mask_email(e.strip()) for e in pending['email'].split(','))
        return render_template('admin_hod_dean_delete.html', user=user, masked=masked)

    if not verification.check(admin['id'], purpose, request.form.get('code')):
        audit('admin.hod_dean_delete_failed', 'users', uid, 'Wrong or expired code')
        flash('Wrong or expired code. Request a new code and try again.', 'error')
        return redirect(url_for('admin.hod_dean_accounts'))

    ident = f"{user['role']} {user['emp_code'] or user['username']} ({user['name']})"
    conn = db.get_db()
    try:
        credentials, report_access_detached = _delete_staff_account(conn, uid)
        conn.commit()
    except Exception:
        # Full detail goes to the server log only; the admin sees a safe message.
        current_app.logger.exception('Deleting HOD/Dean account id=%s failed', uid)
        try:
            conn.rollback()
        except Exception:
            pass
        audit('admin.hod_dean_delete_failed', 'users', uid,
              'Deletion failed and was rolled back; nothing was changed')
        flash('The account could not be deleted, and nothing was changed. '
              'Please try again; if it keeps failing, contact the system administrator.',
              'error')
        return redirect(url_for('admin.hod_dean_accounts'))
    extra = ''
    if credentials['student_authenticators'] or credentials['student_backup_codes']:
        extra += (f"; removed authenticator credential ({credentials['student_authenticators']})"
                  f" and backup codes ({credentials['student_backup_codes']})")
    if report_access_detached:
        extra += f'; detached from {report_access_detached} teacher-report access setting(s)'
    audit('admin.hod_dean_deleted', 'users', uid, f'Permanently deleted {ident}{extra}')
    # Tell the person their account was removed (best effort: a mail problem
    # must never undo or block the deletion that already succeeded).
    notice = ''
    if user['email']:
        subject, text, html = mailer.account_removed_email(
            user['role'], user['name'], user['emp_code'] or user['username'])
        if mailer.send_email(user['email'], subject, text, html):
            notice = f" A removal notice was e-mailed to {user['email']}."
        else:
            notice = ' (The removal notice e-mail could not be sent.)'
    flash(f'{ident} was permanently deleted.{notice}', 'success')
    return redirect(url_for('admin.hod_dean_accounts'))
