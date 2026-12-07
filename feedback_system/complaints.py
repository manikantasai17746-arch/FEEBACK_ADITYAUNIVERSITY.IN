"""Student issue reports, independent of faculty feedback and its answers."""
from datetime import datetime
from io import BytesIO
from itertools import groupby
from uuid import UUID, uuid4

from flask import Response, abort, current_app, flash, redirect, render_template, request, url_for

from . import db, services
from .security import audit


CATEGORIES = {
    'fans': 'Fans',
    'lighting': 'Lighting',
    'lab': 'Lab facilities',
    'classroom': 'Classroom',
    'other': 'Other college issue',
}
STATUSES = {'pending': 'Pending', 'in_progress': 'In Progress', 'resolved': 'Resolved'}
MAX_DESCRIPTION = 2000


EXPORT_COLUMNS = {
    'serial': ('S.No', 7), 'description': ('Description', 57),
    'category': ('Category', 17), 'hod': ('Assigned HOD', 21),
    'date': ('Date', 24), 'status': ('Status', 15),
}
PREVIEW_LIMIT = 50


def report_context(student_id, forms=None):
    """The student's latest active enrollment. The complaint box is always available.

    ``forms`` is accepted only so existing callers keep working.
    """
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


def report_form(context, category='', description='', submission_key=None):
    return {
        'context': context, 'categories': CATEGORIES, 'category': category,
        'description': description, 'maximum': MAX_DESCRIPTION,
        'submission_key': submission_key or uuid4().hex,
    }


def submit(student_id):
    context = report_context(student_id)
    if context is None:
        abort(403)
    category = request.form.get('category', '')
    description = request.form.get('description', '').strip()
    try:
        key = UUID(request.form.get('submission_key', '')).hex
    except ValueError:
        abort(400)
    if category not in CATEGORIES or not description or len(description) > MAX_DESCRIPTION:
        return render_template(
            'student_complaint.html', report=report_form(context, category, description, key),
            complaint_error=f'Choose a category and enter a description of up to {MAX_DESCRIPTION} characters.',
        ), 422
    # A complaint is only accepted with a current code from the student's authenticator app.
    from . import authenticator
    if not authenticator.is_active(student_id):
        flash('Set up your authenticator app before submitting a complaint.', 'warning')
        return redirect(url_for('auth.setup_authenticator'))
    try:
        ok, reason = authenticator.verify_second_factor(student_id, request.form.get('code'))
    except authenticator.AuthenticatorConfigError:
        current_app.logger.exception('Authenticator secret could not be read for user %s', student_id)
        ok, reason = False, 'unavailable'
    if not ok:
        error = {
            'locked': 'Too many incorrect codes. Please wait a few minutes and try again.',
            'unavailable': 'Authenticator verification is not available right now. '
                           'Please contact the administrator.',
        }.get(reason, 'That authenticator code is not correct. Check your app and try again.')
        return render_template(
            'student_complaint.html', report=report_form(context, category, description, key),
            complaint_error=error,
        ), 422
    db.execute("""
        INSERT INTO student_complaints
            (student_user_id, branch_id, semester_id, timetable_id, academic_year_id,
             submission_key, category, description)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(student_user_id, submission_key) DO NOTHING
    """, (student_id, context['branch_id'], context['semester_id'], context['timetable_id'],
          context['academic_year_id'], key, category, description))
    flash('Your college issue was submitted.', 'success')
    return redirect(url_for('student.dashboard'))


def _filters():
    filters = {}
    for key in ('department', 'semester'):
        selection = request.args.get(key, type=int)
        if selection is not None and 0 < selection <= 2147483647:
            filters[key] = selection
    return filters


def _dean_rows():
    """Return complaints using the same department and semester filters for page and export."""
    filters = _filters()
    conditions, params = [], []
    if 'department' in filters:
        conditions.append('c.branch_id=?')
        params.append(filters['department'])
    if 'semester' in filters:
        conditions.append('c.semester_id=?')
        params.append(filters['semester'])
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
               s.number AS semester, b.name AS department, b.id AS department_id
    """ + hod_name + """
        FROM student_complaints c JOIN semesters s ON s.id=c.semester_id
        JOIN branches b ON b.id=c.branch_id
    """ + where + ' ORDER BY c.created_at DESC, c.id DESC', tuple(params))
    return filters, rows


def staff_list(actor):
    if actor['role'] != 'dean':
        abort(403)
    filters, rows = _dean_rows()
    return render_template(
        'staff_complaints.html', rows=rows, categories=CATEGORIES, statuses=STATUSES,
        export_columns=EXPORT_COLUMNS, export_preview=_preview_groups(rows),
        preview_limit=PREVIEW_LIMIT,
        departments=db.query('SELECT id, name FROM branches ORDER BY name'),
        semesters=db.query('SELECT id, number FROM semesters ORDER BY number'), filters=filters,
    )


def _excel_text(value):
    """Stop spreadsheet formula injection from student-written text (=, +, -, @)."""
    text = '' if value is None else str(value)
    return "'" + text if text[:1] in ('=', '+', '-', '@', '\t', '\r') else text


def _export_order(rows):
    return sorted(rows, key=lambda row: (row['semester'], row['department'].casefold(),
                                         row['department_id']))


def _export_values(index, complaint):
    return {
        'serial': index,
        'description': complaint['description'],
        'category': CATEGORIES.get(complaint['category'], complaint['category']),
        'hod': complaint['hod_name'] or 'Unassigned',
        'date': services.format_deadline(complaint['created_at']),
        'status': STATUSES.get(complaint['status'], complaint['status']),
    }


def _preview_groups(rows):
    from .summary_excel import _roman

    groups = []
    sample = _export_order(rows)[:PREVIEW_LIMIT]
    for (_, semester, department), complaints in groupby(
            sample, key=lambda row: (row['department_id'], row['semester'], row['department'])):
        groups.append({
            'title': f'Student Complaints ({_roman(semester)} Semester)',
            'department': department.upper(),
            'rows': [_export_values(index, row) for index, row in enumerate(complaints, 1)],
        })
    return groups


def _column_keys(raw):
    requested = dict.fromkeys(key.strip() for key in (raw or '').split(','))
    return tuple(key for key in requested if key in EXPORT_COLUMNS) or tuple(EXPORT_COLUMNS)


def build_xlsx(rows, semester=None, department=None, columns=None):
    """Portrait workbook with the reference's logo, semester title and department bands."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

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

    columns = columns or tuple(EXPORT_COLUMNS)
    headers, widths = zip(*(EXPORT_COLUMNS[key] for key in columns))
    if sum(widths) < 48:
        widths = tuple(round(width * 48 / sum(widths)) for width in widths)
    last = get_column_letter(len(columns))
    yellow = PatternFill('solid', fgColor='FFFF00')
    header_fill = PatternFill('solid', fgColor='E8EDF6')
    border = Border(bottom=Side(style='thin', color='D9DDE5'))
    ordered = _export_order(rows)
    semesters = {number: list(group) for number, group in
                 groupby(ordered, key=lambda r: r['semester'])} or {semester: []}
    wb = Workbook()
    wb.remove(wb.active)
    for number, complaints in semesters.items():
        suffix = f' ({_roman(number)} Semester)' if number else ''
        ws = wb.create_sheet(f'{_roman(number)} Semester' if number else 'Student Complaints')
        for index, width in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(index)].width = width
        if len(columns) > 1:
            ws.merge_cells(f'A1:{last}1')
        logo_height = _add_logo(ws, widths)
        ws.row_dimensions[1].height = max(55, (logo_height + 12) * .75)
        text_band(ws, 2, 'Student Complaints' + suffix, 14, bold=True)
        ws.row_dimensions[2].height = 24
        ws.freeze_panes = 'A3'
        ws.sheet_view.showGridLines = False
        ws.page_setup.orientation = 'portrait'
        ws.page_setup.paperSize = ws.PAPERSIZE_A4
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.print_title_rows = '1:2'
        row_number = 3
        for _, group in groupby(complaints, key=lambda r: r['department_id']):
            group = list(group)
            text_band(ws, row_number, group[0]['department'].upper(), 12, yellow, bold=True)
            ws.row_dimensions[row_number].height = 24
            row_number += 1
            for column, label in enumerate(headers, 1):
                cell = ws.cell(row_number, column, label)
                cell.font = Font(name='Times New Roman', size=12, bold=True)
                cell.fill = header_fill
                cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
            ws.row_dimensions[row_number].height = 22
            row_number += 1
            for index, complaint in enumerate(group, 1):
                data = _export_values(index, complaint)
                values = [data[key] if key == 'serial' else _excel_text(data[key]) for key in columns]
                for column, (key, value) in enumerate(zip(columns, values), 1):
                    cell = ws.cell(row_number, column, value)
                    if isinstance(value, str):
                        cell.data_type = 's'
                    cell.font = Font(name='Times New Roman', size=12)
                    cell.border = border
                    cell.alignment = Alignment(horizontal='left' if key == 'description' else 'center',
                                               vertical='top', wrap_text=True)
                lines = max(sum(_lines(line, width) for line in str(value or '').split('\n'))
                            for value, width in zip(values, widths))
                ws.row_dimensions[row_number].height = min(409, max(22, 16 * lines + 8))
                row_number += 1
            row_number += 1
        if not complaints:
            if department:
                text_band(ws, row_number, department.upper(), 12, yellow, bold=True)
                row_number += 1
            text_band(ws, row_number, 'No complaints match these filters.', 12)
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_xlsx(actor):
    if actor['role'] != 'dean':
        abort(403)
    filters, rows = _dean_rows()
    sem = db.query('SELECT number FROM semesters WHERE id=?', (filters['semester'],), one=True) \
        if 'semester' in filters and not rows else None
    branch = db.query('SELECT name FROM branches WHERE id=?', (filters['department'],), one=True) \
        if 'department' in filters and not rows else None
    data = build_xlsx(rows, semester=sem['number'] if sem else None,
                      department=branch['name'] if branch else None,
                      columns=_column_keys(request.args.get('cols')))
    audit('complaint.export', 'student_complaints', 0, f'xlsx, {len(rows)} row(s)', actor=actor)
    return Response(
        data, mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        headers={
            'Content-Disposition': f"attachment; filename=student_complaints_{actor['role']}"
                                   f"_{datetime.utcnow():%Y%m%d}.xlsx",
            'Content-Length': str(len(data)),
            'Cache-Control': 'no-store',
        })


def update_status(actor, complaint_id):
    if actor['role'] != 'dean':
        abort(403)
    complaint = db.query('SELECT status FROM student_complaints WHERE id=?',
                         (complaint_id,), one=True)
    if complaint is None:
        abort(404)
    status = request.form.get('status')
    prior_status = request.form.get('prior_status')
    if status not in STATUSES or prior_status not in STATUSES:
        abort(400)
    if status != complaint['status']:
        conn = db.get_db()
        try:
            updated = conn.execute("""
                UPDATE student_complaints SET status=? WHERE id=? AND status=? AND status<>?
                RETURNING student_user_id, category
            """, (status, complaint_id, prior_status, status)).fetchone()
            if updated is not None and updated['student_user_id'] is not None:
                category = CATEGORIES.get(updated['category'], 'college issue')
                conn.execute("""
                    INSERT INTO notifications(user_id, kind, title, body) VALUES (?, 'info', ?, ?)
                """, (updated['student_user_id'], f'Complaint #{complaint_id} · {STATUSES[status]}',
                      f'The Dean updated your {category} complaint from {STATUSES[prior_status]} '
                      f'to {STATUSES[status]}.'))
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        if updated is not None:
            audit('complaint.status', 'student_complaints', complaint_id, status, actor=actor)
            flash('Complaint status updated.', 'success')
        else:
            flash('This complaint changed since you opened the page. Review its current status.', 'warning')
    return redirect(url_for('dean.student_complaints', **_filters()))
