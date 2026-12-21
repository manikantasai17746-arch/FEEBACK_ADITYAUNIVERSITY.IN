"""Student issue reports, independent of faculty feedback and its answers."""
import re
from datetime import datetime
from io import BytesIO
from itertools import groupby
from uuid import UUID, uuid4

from flask import Response, abort, flash, redirect, render_template, request, session, url_for

from . import authenticator, db, semester_lifecycle, services, verification
from .security import audit, current_user, scoped_branches, student_college_email


CATEGORIES = {
    'fans': 'Fans',
    'lighting': 'Lighting',
    'lab': 'Lab facilities',
    'classroom': 'Classroom',
    'hostel': 'Hostel',
    'bus': 'Bus transport',
    'ragging': 'Ragging (general)',
    'ragging_bus': 'Ragging on the bus',
    'ragging_campus': 'Ragging on campus',
    'other': 'Other issues',
}
STATUSES = {'pending': 'Pending', 'in_progress': 'In Progress', 'resolved': 'Resolved'}
STAFF_ROLES = ('dean', 'admin')
MAX_DESCRIPTION = 2000
MAX_LOCATION = 100
REQUIRED_LOCATIONS = {'ragging_campus'}
LOCATION_LABELS = {'bus': 'Bus number', 'ragging_bus': 'Bus number', 'ragging_campus': 'Campus name'}


EXPORT_COLUMNS = {
    'serial': ('S.No', 7), 'description': ('Description', 57),
    'hod': ('Assigned HOD', 21),
    'date': ('Date', 24), 'status': ('Status', 15),
}
PREVIEW_LIMIT = 50
STANDARD_COLUMNS = ('serial', 'description')
# Category is not a column: each category is a heading row with its suggestions underneath.


def report_context(student_id):
    """Resolve the reporting student's enrollment independently of feedback progress."""
    return db.query("""
        SELECT t.branch_id, e.semester_id, e.timetable_id,
               COALESCE(e.academic_year_id, t.academic_year_id) AS academic_year_id,
               b.name AS department, s.number AS semester
        FROM enrollments e
        JOIN timetables t ON t.id=e.timetable_id AND t.is_deleted=0
        JOIN branches b ON b.id=t.branch_id
        JOIN semesters s ON s.id=e.semester_id
        LEFT JOIN academic_years ay ON ay.id=COALESCE(e.academic_year_id, t.academic_year_id)
        WHERE e.student_user_id=? AND e.is_deleted=0
        ORDER BY COALESCE(ay.is_active, 0) DESC, ay.name DESC NULLS LAST, s.number DESC, e.id DESC
        LIMIT 1
    """, (student_id,), one=True)


PHASE_ORDER = ('phase1', 'phase2')


def completed_phase(student_id, context, forms=None):
    """The latest phase whose feedback the student has finished, or None.

    A student has finished a phase once no open form is left to fill in for the current
    semester and at least one Phase 1 / Phase 2 form was submitted.  Phase 2 wins over Phase 1.
    """
    if forms is None:
        forms = services.student_forms(student_id)
    forms = [f for f in forms if f.get('semester') == context['semester']]
    if any(f['status'] == 'open' and not f['submission_id'] for f in forms):
        return None
    done = {f.get('phase') for f in forms if f['submission_id']}
    return next((phase for phase in reversed(PHASE_ORDER) if phase in done), None)


def phase_used(student_id, context, phase):
    return db.query("""SELECT id FROM student_complaints
        WHERE student_user_id=? AND semester_id=? AND COALESCE(academic_year_id, 0)=?
          AND phase=?""", (student_id, context['semester_id'],
                            context['academic_year_id'] or 0, phase), one=True) is not None


def eligible_phase(student_id, context=None, forms=None):
    """The phase the student may still file a complaint for, else None.

    A complaint is allowed only after finishing the feedback forms of a phase, and only once
    per phase (Phase 1, then Phase 2).
    """
    context = context or report_context(student_id)
    if context is None:
        return None
    phase = completed_phase(student_id, context, forms)
    return phase if phase and not phase_used(student_id, context, phase) else None


def report_form(context, category='', description='', submission_key=None, phase=None):
    user = current_user()
    email = student_college_email(user['roll'])
    return {
        'verify': not submission_key or submission_key != session.get('final_complaint_key'),
        'email': email if user.get('email_verified') and email == (user['email'] or '').lower() else None,
        'context': context, 'phase': phase,
        'phase_label': services.PHASE_LABELS.get(phase),
        'categories': CATEGORIES, 'category': category,
        'description': description, 'maximum': MAX_DESCRIPTION,
        'required_locations': REQUIRED_LOCATIONS,
        'location_labels': LOCATION_LABELS, 'location_maximum': MAX_LOCATION,
        'submission_key': submission_key or uuid4().hex,
    }


def final_report(student_id):
    """The complaint form shown right after the student finishes a phase, if still allowed."""
    key = session.get('final_complaint_key')
    context = report_context(student_id) if key else None
    phase = eligible_phase(student_id, context) if context else None
    return report_form(context, submission_key=key, phase=phase) if phase else None


def submit(student_id):
    context = report_context(student_id)
    if context is None:
        abort(403)
    phase = eligible_phase(student_id, context)
    if phase is None:
        flash('You can report a college issue once after you complete each feedback phase.', 'warning')
        return redirect(url_for('student.dashboard'))
    category = request.form.get('category', '')
    description = request.form.get('description', '').strip()
    try:
        key = UUID(request.form.get('submission_key', '')).hex
    except ValueError:
        abort(400)
    report = report_form(context, category, description, key, phase)
    location_label = LOCATION_LABELS.get(category)
    location = request.form.get('location', '').strip() if location_label else ''
    report['location'] = location
    action = request.form.get('action', 'authenticator')
    def page(error=None, status=422):
        return render_template('student_complaint.html', report=report, complaint_error=error,
                               email_mode=action in ('send_email', 'verify_email')), status

    if category not in CATEGORIES or not description or len(description) > MAX_DESCRIPTION:
        return page(f'Choose a category and enter a description of up to {MAX_DESCRIPTION} characters.')
    if category in REQUIRED_LOCATIONS and not location:
        return page('Enter the campus name.')
    if location and (len(location) > MAX_LOCATION or not location.isprintable()):
        return page(f'Enter the {location_label.lower()} using up to {MAX_LOCATION} characters.')
    if db.query('SELECT id FROM student_complaints WHERE student_user_id=? AND submission_key=?',
                (student_id, key), one=True):
        return redirect(url_for('student.dashboard'))
    if report['verify']:
        if action == 'switch_authenticator':
            return page(status=200)
        if action == 'send_email':
            if not report['email']:
                return page('A verified college email is required.')
            error = verification.send_student_code(current_user(), report['email'],
                                                   verification.STUDENT_COMPLAINT, binding=key)
            if error:
                return page(error)
            flash('Check your college inbox for a six-digit code. It expires in 10 minutes.', 'info')
            return page(status=200)
        code = request.form.get('code', '').strip()
        ok = False
        if len(code) == 6 and code.isascii() and code.isdigit():
            if action == 'verify_email':
                ok = verification.check_complaint_code(student_id, report['email'], key, code)
            elif action == 'authenticator':
                try:
                    ok, _ = authenticator.verify_second_factor(student_id, code)
                except authenticator.AuthenticatorConfigError:
                    return page('Authenticator verification is unavailable. Try your verified college email.')
        if not ok:
            return page('Enter a valid six-digit code for this complaint.')
    if location:
        description = f'{location_label}: {location}\n{description}'
    # No conflict target: a repeat of the same key or of the same phase is ignored (one per phase).
    db.execute("""
        INSERT INTO student_complaints
            (student_user_id, branch_id, semester_id, timetable_id, academic_year_id,
             submission_key, category, description, phase)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT DO NOTHING
    """, (student_id, context['branch_id'], context['semester_id'], context['timetable_id'],
          context['academic_year_id'], key, category, description, phase))
    session.pop('final_complaint_key', None)
    if db.query('SELECT id FROM student_complaints WHERE student_user_id=? AND submission_key=?',
                (student_id, key), one=True):
        # Next: the student's progress page, then the anonymous-ID logout, then the dashboard.
        flash('Your college issue was submitted. Thank you!', 'success')
        return redirect(url_for('student.progress'))
    flash('You have already reported a college issue for this phase.', 'warning')
    return redirect(url_for('student.dashboard'))


def _filters():
    filters = {}
    # Departments are multi-select (?department=1&department=3); a single value still works.
    departments = []
    for raw in request.args.getlist('department'):
        if raw.isdigit() and 0 < int(raw) <= 2147483647 and int(raw) not in departments:
            departments.append(int(raw))
    if departments:
        filters['department'] = departments
    selection = request.args.get('semester', type=int)
    if selection is not None and 0 < selection <= 2147483647:
        filters['semester'] = selection
    year = request.args.get('academic_year_id', type=int)
    if year is not None and 0 < year <= 2147483647:
        filters['academic_year_id'] = year
    query = request.args.get('q', '').strip()[:120]
    if query:
        filters['q'] = query
    status = request.args.get('status')
    if status in STATUSES:
        filters['status'] = status
    phase = request.args.get('phase')
    if phase in PHASE_ORDER:
        filters['phase'] = phase
    if request.args.get('view') == 'archived':
        filters['view'] = 'archived'
    return filters


def _visible_branch_ids(actor):
    """Departments whose complaints this actor may see. None means all (Admin)."""
    if actor['role'] == 'admin':
        return None
    return {b['id'] for b in scoped_branches(actor, all_departments=True)}


def _can_see(actor, branch_id):
    allowed = _visible_branch_ids(actor)
    return allowed is None or branch_id in allowed


# Derive the view from the timetable, including old records without a stored year.
# A restored semester brings back only suggestions that are still unresolved.
_ARCHIVED = "(c.status='resolved' OR " + semester_lifecycle.archived_term_clause('t') + ")"


def _dean_rows(actor):
    """Return complaints using the same department and semester filters for page and export."""
    filters = _filters()
    conditions, params = [], []
    # A Dean sees only complaints from departments in their own school.
    allowed = _visible_branch_ids(actor)
    if allowed is not None:
        if allowed:
            conditions.append('c.branch_id IN (%s)' % ','.join('?' * len(allowed)))
            params.extend(sorted(allowed))
        else:
            conditions.append('1=0')
    if 'department' in filters:
        conditions.append('c.branch_id IN (%s)' % ','.join('?' * len(filters['department'])))
        params.extend(filters['department'])
    if 'semester' in filters:
        conditions.append('c.semester_id=?')
        params.append(filters['semester'])
    if 'phase' in filters:
        conditions.append('c.phase=?')
        params.append(filters['phase'])
    if 'status' in filters:
        conditions.append('c.status=?')
        params.append(filters['status'])
    if 'academic_year_id' in filters:
        conditions.append('t.academic_year_id=?')
        params.append(filters['academic_year_id'])
    if 'q' in filters:
        literal = filters['q'].replace('!', '!!').replace('%', '!%').replace('_', '!_')
        conditions.append("LOWER(c.description) LIKE LOWER(?) ESCAPE '!'")
        params.append('%' + literal + '%')
    conditions.append(_ARCHIVED if filters.get('view') == 'archived' else 'NOT ' + _ARCHIVED)
    where = ' WHERE ' + ' AND '.join(conditions) if conditions else ''
    # An exact timetable allocation takes precedence over a legacy department scope.
    hod_name = """, COALESCE(
        (SELECT COALESCE(NULLIF(h.name, ''), h.username)
         FROM hod_allocations ha JOIN users h ON h.id=ha.hod_user_id
         WHERE ha.academic_year_id=c.academic_year_id AND ha.branch_id=c.branch_id
           AND ha.semester_id=c.semester_id AND ha.timetable_id=c.timetable_id
           AND h.role='hod' AND h.is_active=1),
        (SELECT COALESCE(NULLIF(h.name, ''), h.username)
         FROM user_department_scopes scope JOIN users h ON h.id=scope.user_id
         WHERE scope.branch_id=c.branch_id AND h.role='hod' AND h.is_active=1
           AND NOT EXISTS (SELECT 1 FROM hod_allocations ha WHERE ha.hod_user_id=h.id)
         ORDER BY scope.is_primary DESC, h.id LIMIT 1)
    ) AS hod_name"""
    rows = db.query("""
        SELECT c.id, c.category, c.description, c.status, c.created_at,
               s.number AS semester, b.name AS department, b.id AS department_id,
               ay.name AS academic_year, COALESCE(t.name, '') AS timetable
    """ + hod_name + """
        FROM student_complaints c JOIN semesters s ON s.id=c.semester_id
        JOIN branches b ON b.id=c.branch_id
        LEFT JOIN timetables t ON t.id=c.timetable_id
        LEFT JOIN academic_years ay ON ay.id=t.academic_year_id
    """ + where + ' ORDER BY c.created_at DESC, c.id DESC', tuple(params))
    # Branch wise, then semester and time table; the sort is stable, so newest stays first.
    rows = sorted(rows, key=lambda r: (r['department'].casefold(), r['department_id'],
                                       r['semester'], _timetable_key(r['timetable'])))
    return filters, rows


def _timetable_key(name):
    """Natural order, so Time Table-2 comes before Time Table-10."""
    return [int(part) if part.isdigit() else part.casefold() for part in re.split(r'(\d+)', name)]


def _check_staff(actor):
    if actor['role'] not in STAFF_ROLES:
        abort(403)


def _endpoints(actor):
    """Dean and Admin share one page; each role's own routes are used for links and redirects."""
    prefix = 'admin' if actor['role'] == 'admin' else 'dean'
    endpoints = {'page': f'{prefix}.student_complaints', 'export': f'{prefix}.student_complaints_export'}
    return endpoints


def staff_list(actor):
    _check_staff(actor)
    filters, rows = _dean_rows(actor)
    endpoints = _endpoints(actor)
    current_view = 'archived' if filters.get('view') == 'archived' else 'active'
    allowed = _visible_branch_ids(actor)
    scope_sql, scope_args = '', ()
    if allowed is not None:
        scope_sql = ' WHERE c.branch_id IN (%s)' % (','.join('?' * len(allowed)) or 'NULL')
        scope_args = tuple(sorted(allowed))
    counts = db.query(f"""
        SELECT COUNT(*) - COALESCE(SUM(flag), 0) AS active, SUM(flag) AS archived
        FROM (SELECT CASE WHEN {_ARCHIVED} THEN 1 ELSE 0 END AS flag
              FROM student_complaints c LEFT JOIN timetables t ON t.id=c.timetable_id
              {scope_sql}) scoped""", scope_args, one=True)
    base = {key: value for key, value in filters.items() if key != 'view'}
    view_tabs = [
        {'key': 'active', 'label': 'Active', 'count': counts['active'] or 0,
         'url': url_for(endpoints['page'], **base)},
        {'key': 'archived', 'label': 'Archived', 'count': counts['archived'] or 0,
         'url': url_for(endpoints['page'], view='archived', **base)},
    ]
    return render_template(
        'staff_complaints.html', rows=rows, categories=CATEGORIES, statuses=STATUSES,
        endpoints=endpoints,
        view_tabs=view_tabs, current_view=current_view,
        export_columns=EXPORT_COLUMNS, standard_columns=STANDARD_COLUMNS, export_preview=_preview_groups(rows),
        preview_limit=PREVIEW_LIMIT,
        category_counts={key: sum(1 for row in rows if row['category'] == key) for key in CATEGORIES},
        departments=sorted(scoped_branches(actor, all_departments=True), key=lambda b: b['name'])
        if actor['role'] != 'admin' else db.query('SELECT id, name FROM branches ORDER BY name'),
        years=db.query('SELECT DISTINCT ay.id, ay.name FROM student_complaints c '
                       'JOIN timetables t ON t.id=c.timetable_id '
                       'JOIN academic_years ay ON ay.id=t.academic_year_id' + scope_sql +
                       ' ORDER BY ay.name DESC', scope_args),
        semesters=db.query('SELECT id, number FROM semesters ORDER BY number'), filters=filters,
    )


def _excel_text(value):
    """Stop spreadsheet formula injection from student-written text (=, +, -, @)."""
    text = '' if value is None else str(value)
    return "'" + text if text[:1] in ('=', '+', '-', '@', '\t', '\r') else text


def _export_order(rows):
    return sorted(rows, key=lambda row: (row['department'].casefold(), row['department_id'],
                                         row['semester'], _timetable_key(row['timetable']),
                                         _category_label(row['category']).casefold()))


def _sheet_name(branch):
    """Excel sheet names allow at most 31 characters and none of [ ] : * ? / \\"""
    return re.sub(r'[\[\]:*?/\\]+', ' ', branch).strip()[:31] or 'Branch'


def _export_values(index, complaint):
    return {
        'serial': index,
        'description': complaint['description'],
        'hod': complaint['hod_name'] or 'Unassigned',
        'date': services.format_deadline(complaint['created_at']),
        'status': STATUSES.get(complaint['status'], complaint['status']),
    }


def _category_label(key):
    return CATEGORIES.get(key, key)


def _preview_groups(rows):
    """Preview tables by branch and Time Table, with all categories together.

    At most PREVIEW_LIMIT rows per category; each row keeps its category key so the dialog
    can filter, or regroup into one set of tables per category.
    """
    from .summary_excel import _roman

    used = {}
    sample = []
    for row in _export_order(rows):
        used[row['category']] = used.get(row['category'], 0) + 1
        if used[row['category']] <= PREVIEW_LIMIT:
            sample.append(row)
    groups = []
    for (_, semester, department, timetable), complaints in groupby(
            sample, key=lambda row: (row['department_id'], row['semester'], row['department'],
                                     row['timetable'])):
        groups.append({
            'title': f'Suggestions to Management ({_roman(semester)} Semester)',
            'department': ' \u00b7 '.join(filter(None, (department, timetable))).upper(),
            'rows': [dict(_export_values(index, row), category_key=row['category'],
                                    category=_category_label(row['category']))
                     for index, row in enumerate(complaints, 1)],
        })
    return groups


def _category_keys(raw):
    """None when the filter is absent (all categories); otherwise the valid keys asked for."""
    if raw is None:
        return None
    return {key.strip() for key in raw.split(',') if key.strip() in CATEGORIES}


def _column_keys(raw):
    requested = dict.fromkeys(key.strip() for key in (raw or '').split(','))
    return tuple(key for key in requested if key in EXPORT_COLUMNS) or STANDARD_COLUMNS


def _suggestion_sections(group, category_first, split):
    """Yield headings and the rows that share one serial-number sequence."""
    if category_first:
        group = sorted(group, key=lambda r: (_category_label(r['category']).casefold(),
                                             r['category'], _timetable_key(r['timetable']), r['timetable']))
    for category, suggestions in groupby(group, key=lambda r: r['category']):
        if not category_first:
            yield None if split else _category_label(category), None, suggestions
            continue
        heading = _category_label(category).upper()
        for timetable, items in groupby(suggestions, key=lambda r: r['timetable']):
            yield heading, (timetable or 'Unassigned timetable').upper(), items
            heading = None


def build_xlsx(rows, semester=None, department=None, columns=None, split=False, *, category_first=False):
    """Portrait workbook with the reference's logo, semester title and department bands.

    ``split`` puts every complaint category on its own sheet (department/semester bands inside)
    instead of one sheet per branch. The Dean's direct download groups timetables under categories.
    """
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.page import PageMargins

    from .summary_excel import _add_logo, _lines, _roman

    def text_band(ws, row, value, size, fill=None, bold=False):
        if len(columns) > 1:
            ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=len(columns))
        cell = ws.cell(row, 1, value)
        cell.data_type = 's'
        cell.font = Font(name='Times New Roman', size=size, bold=bold)
        cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        if fill:
            cell.fill = fill

    columns = columns or STANDARD_COLUMNS
    headers, widths = zip(*(EXPORT_COLUMNS[key] for key in columns))
    # Excel scales wide tables down but does not stretch narrow ones to fill A4.
    # Give spare space to the narrative and keep the serial column compact.
    target_width = 116
    if sum(widths) < target_width:
        if 'description' in columns:
            widths = tuple(w + (target_width - sum(widths) if k == 'description' else 0)
                           for k, w in zip(columns, widths))
        else:
            widths = tuple(round(w * target_width / sum(widths)) for w in widths)
    last = get_column_letter(len(columns))
    yellow = PatternFill('solid', fgColor='FFFF00')
    header_fill = PatternFill('solid', fgColor='E8EDF6')
    category_fill = PatternFill('solid', fgColor='DCE6F1')
    line = Side(style='thin', color='FF202020')
    border = Border(left=line, right=line, top=line, bottom=line)
    header_border = Border(left=line, right=line, top=line,
                           bottom=Side(style='medium', color='FF202020'))
    ordered = _export_order(rows)
    if split and ordered:
        sheets = [(_category_label(key)[:31], f' \u00b7 {_category_label(key)}',
                   [row for row in ordered if row['category'] == key])
                  for key in sorted({r['category'] for r in ordered},
                                    key=lambda k: _category_label(k).casefold())]
    else:
        split = False
        sheets = []
        for _, group in groupby(ordered, key=lambda r: r['department_id']):
            group = list(group)
            numbers = {r['semester'] for r in group}
            sheets.append((_sheet_name(group[0]['department']),
                           f' ({_roman(min(numbers))} Semester)' if len(numbers) == 1 else '',
                           group))
        if not sheets:
            sheets = [(f'{_roman(semester)} Semester' if semester else 'Suggestions to Management',
                       f' ({_roman(semester)} Semester)' if semester else '', [])]
    wb = Workbook()
    wb.remove(wb.active)
    for sheet_name, suffix, complaints in sheets:
        ws = wb.create_sheet(sheet_name)
        for index, width in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(index)].width = width
        if len(columns) > 1:
            ws.merge_cells(f'A1:{last}1')
        logo_height = _add_logo(ws, widths)
        ws.row_dimensions[1].height = max(55, (logo_height + 12) * .75)
        text_band(ws, 2, 'Suggestions to Management' + suffix, 14, bold=True)
        ws.row_dimensions[2].height = 24
        ws.freeze_panes = 'A3'
        ws.sheet_view.showGridLines = False
        ws.page_setup.orientation = 'portrait'
        ws.page_setup.paperSize = ws.PAPERSIZE_A4
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        # Margins in cm (openpyxl takes inches); table centred horizontally.
        ws.page_margins = PageMargins(**{side: cm / 2.54 for side, cm in (
            ('left', .8), ('right', .8), ('top', 1), ('bottom', 1),
            ('header', .4), ('footer', .4))})
        ws.print_options.horizontalCentered = True
        row_number = 3
        mixed = len({r['semester'] for r in complaints}) > 1
        by_department = lambda r: (r['semester'], r['department_id'], None if category_first else r['timetable'])
        for (_, _, timetable), group in groupby(complaints, key=by_department):
            group = list(group)
            band = ' \u00b7 '.join(filter(None, (group[0]['department'],
                                                timetable))).upper()
            if split or mixed:
                band += f' \u00b7 {_roman(group[0]["semester"])} SEMESTER'
            text_band(ws, row_number, band, 12, yellow, bold=True)
            ws.row_dimensions[row_number].height = 24
            row_number += 1
            if not ws.print_title_rows:
                # Repeat only the column labels on subsequent printed pages.
                ws.print_title_rows = f'{row_number}:{row_number}'
            for column, label in enumerate(headers, 1):
                cell = ws.cell(row_number, column, label)
                cell.font = Font(name='Times New Roman', size=12, bold=True)
                cell.fill = header_fill
                cell.border = header_border
                cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
            ws.row_dimensions[row_number].height = 22
            row_number += 1
            for category, section, items in _suggestion_sections(group, category_first, split):
                for heading, centered in ((category, category_first), (section, False)):
                    if not heading:
                        continue
                    text_band(ws, row_number, heading, 11, category_fill, bold=True)
                    if not centered:
                        ws.cell(row_number, 1).alignment = Alignment(horizontal='left', vertical='center',
                                                                     indent=1)
                    for column in range(1, len(columns) + 1):
                        ws.cell(row_number, column).border = border
                    ws.row_dimensions[row_number].height = 21
                    row_number += 1
                for index, complaint in enumerate(items, 1):
                    data = _export_values(index, complaint)
                    values = [data[key] if key == 'serial' else _excel_text(data[key]) for key in columns]
                    for column, (key, value) in enumerate(zip(columns, values), 1):
                        cell = ws.cell(row_number, column, value)
                        if isinstance(value, str):
                            cell.data_type = 's'
                        cell.font = Font(name='Times New Roman', size=11)
                        cell.border = border
                        cell.alignment = Alignment(horizontal='left' if key == 'description' else 'center',
                                                   vertical='top', wrap_text=True)
                    lines = max(sum(_lines(line, width) for line in str(value or '').split('\n'))
                                for value, width in zip(values, widths))
                    ws.row_dimensions[row_number].height = min(409, max(20, 15 * lines + 5))
                    row_number += 1
            row_number += 1
        if not complaints:
            if department:
                text_band(ws, row_number, department.upper(), 12, yellow, bold=True)
                row_number += 1
            text_band(ws, row_number, 'No complaints match these filters.', 12)
        ws.print_area = f'A1:{last}{ws.max_row}'
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_xlsx(actor):
    _check_staff(actor)
    filters, rows = _dean_rows(actor)
    selected = _category_keys(request.args.get('categories'))
    if selected is not None:
        rows = [row for row in rows if row['category'] in selected]
    split = request.args.get('split') == 'category'
    sem = db.query('SELECT number FROM semesters WHERE id=?', (filters['semester'],), one=True) \
        if 'semester' in filters and not rows else None
    # Only name a department in the header if this actor may see it.
    seen = [d for d in filters.get('department', []) if _can_see(actor, d)]
    branches = db.query('SELECT name FROM branches WHERE id IN (%s) ORDER BY name' % ','.join('?' * len(seen)),
                        tuple(seen)) if seen and not rows else []
    department_label = ', '.join(b['name'] for b in branches) or None
    data = build_xlsx(rows, semester=sem['number'] if sem else None,
                      department=department_label,
                      columns=_column_keys(request.args.get('cols')), split=split,
                      category_first=actor['role'] == 'dean' and 'cols' not in request.args and not split)
    audit('complaint.export', 'student_complaints', 0,
          f'xlsx, {len(rows)} row(s)' + (', sheet per category' if split else ''), actor=actor)
    return Response(
        data, mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        headers={
            'Content-Disposition': f"attachment; filename=student_complaints_{actor['role']}"
                                   f"_{datetime.utcnow():%Y%m%d}.xlsx",
            'Content-Length': str(len(data)),
            'Cache-Control': 'no-store',
        })


def update_status(actor, complaint_id):
    if actor['role'] != 'admin':
        abort(403)
    complaint = db.query('SELECT status, branch_id FROM student_complaints WHERE id=?',
                         (complaint_id,), one=True)
    if complaint is None or not _can_see(actor, complaint['branch_id']):
        abort(404)
    status = request.form.get('status')
    prior_status = request.form.get('prior_status')
    if status not in STATUSES or prior_status not in STATUSES:
        abort(400)
    if status != complaint['status']:
        conn = db.get_db()
        try:
            updated = conn.execute("""
                UPDATE student_complaints
                SET status=?, archived_at=CASE WHEN ?='resolved' THEN CAST(CURRENT_TIMESTAMP AS TEXT) ELSE NULL END
                WHERE id=? AND status=? AND status<>?
                RETURNING id
            """, (status, status, complaint_id, prior_status, status)).fetchone()
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        if updated is not None:
            audit('complaint.status', 'student_complaints', complaint_id, status, actor=actor)
            flash('Complaint status updated.', 'success')
        else:
            flash('This complaint changed since you opened the page. Review its current status.', 'warning')
    return redirect(url_for(_endpoints(actor)['page'], **_filters()))


def bulk_update_status(actor):
    """Change many complaints at once: the ticked rows, or every row matching the current filters."""
    if actor['role'] != 'admin':
        abort(403)
    status = request.form.get('status')
    scope = request.form.get('scope')
    if status not in STATUSES or scope not in ('selected', 'filtered'):
        abort(400)
    filters, rows = _dean_rows(actor)
    endpoints = _endpoints(actor)
    if scope == 'selected':
        ticked = {int(value) for value in request.form.getlist('complaint_ids') if value.isdigit()}
        if not ticked:
            flash('Select at least one complaint first.', 'warning')
            return redirect(url_for(endpoints['page'], **filters))
        ids = [row['id'] for row in rows if row['id'] in ticked]
    else:
        ids = [row['id'] for row in rows]
    if not ids:
        flash('No complaints match these filters.', 'info')
        return redirect(url_for(endpoints['page'], **filters))

    conn = db.get_db()
    try:
        placeholders = ','.join('?' * len(ids))
        changed = conn.execute(f"""
            SELECT id FROM student_complaints
            WHERE id IN ({placeholders}) AND status<>?
        """, (*ids, status)).fetchall()
        for item in changed:
            conn.execute("""
                UPDATE student_complaints
                SET status=?, archived_at=CASE WHEN ?='resolved' THEN CAST(CURRENT_TIMESTAMP AS TEXT) ELSE NULL END
                WHERE id=?
            """, (status, status, item['id']))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    count = len(changed)
    if count:
        audit('complaint.bulk_status', 'student_complaints', 0, f'{count} set to {status}', actor=actor)
        flash(f'{count} complaint(s) updated.', 'success')
    else:
        flash('Those complaints already have this status.', 'info')
    return redirect(url_for(endpoints['page'], **filters))
