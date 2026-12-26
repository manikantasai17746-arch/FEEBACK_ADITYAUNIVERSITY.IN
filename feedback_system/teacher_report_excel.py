"""Excel versions of the "all teachers" report downloads (HOD Teacher Reports).

Same data as the PDFs in :mod:`teacher_report`, laid out as sheets:

* ``build_average_xlsx``  - one "Overall averages" sheet, every teacher's forms and average.
* ``build_reports_xlsx``  - one sheet per teacher with every form/section, like the PDF pages;
  ``with_average=True`` puts the "Overall averages" sheet first.
"""
import re
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .teacher_report import overall_average

_XLSX = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
_HEAD = PatternFill('solid', fgColor='EEEEEE')
_PCT = '0.00"%"'
_BOLD = Font(bold=True)
_WRAP = Alignment(wrap_text=True, vertical='top')
_CENTER = Alignment(horizontal='center', vertical='center', wrap_text=True)


def _put(ws, row, col, value, *, bold=False, fill=None, align=None, pct=False):
    """Write one cell.  Text is stored as text, so '=...' from a student comment is never a formula."""
    cell = ws.cell(row=row, column=col)
    if isinstance(value, str):
        cell.value = value
        cell.data_type = 's'
    elif value is None:
        cell.value = 'No responses' if pct else ''
        cell.data_type = 's'
    else:
        cell.value = value
        if pct:
            cell.number_format = _PCT
    if bold:
        cell.font = _BOLD
    if fill:
        cell.fill = fill
    if align:
        cell.alignment = align
    return cell


def _sheet_name(report, used, number):
    base = re.sub(r'[\[\]:*?/\\]', ' ', str(report.get('emp_code') or '')).strip()
    base = (base if base and base != '—' else f'Teacher {number}')[:28]
    name, extra = base, 2
    while name.lower() in used:
        name = f'{base[:25]} {extra}'
        extra += 1
    used.add(name.lower())
    return name


def _widths(ws, widths):
    for index, width in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(index)].width = width


def _averages_sheet(ws, reports):
    heads = ('Faculty', 'Emp ID', 'No.', 'Feedback', 'Subject', 'Branch-Sem-Section',
             'Students', 'Average')
    for col, text in enumerate(heads, 1):
        _put(ws, 1, col, text, bold=True, fill=_HEAD, align=_CENTER)
    row = 2
    for report in reports:
        for number, entry in enumerate(report['entries'], 1):
            for col, value in enumerate(
                    (report['name'], report['emp_code'], number, entry['category'],
                     entry['subject'], entry['section'], entry['students']), 1):
                _put(ws, row, col, value)
            _put(ws, row, 8, entry['average'], pct=True)
            row += 1
        _put(ws, row, 1, report['name'], bold=True, fill=_HEAD)
        _put(ws, row, 2, report['emp_code'], bold=True, fill=_HEAD)
        for col in range(3, 8):
            _put(ws, row, col, 'Overall Average' if col == 4 else '', bold=True, fill=_HEAD)
        _put(ws, row, 8, overall_average(report['entries']), bold=True, fill=_HEAD, pct=True)
        row += 1
    if row == 2:
        _put(ws, 2, 1, 'No closed feedback forms to report.')
    ws.freeze_panes = 'A2'
    _widths(ws, (28, 12, 6, 14, 34, 24, 10, 14))


def _teacher_sheet(ws, report):
    row = 1
    widest = 3
    for entry in report['entries']:
        for label, value in (('Faculty Name', f"{report['name']} ({report['emp_code']})"),
                             ('Department', entry.get('department') or '-'),
                             ('Subject', entry['subject']),
                             ('Branch-Sem-Section', entry['section'])):
            _put(ws, row, 1, label, bold=True, fill=_HEAD)
            _put(ws, row, 2, value, bold=True)
            row += 1
        row += 1
        for columns, rows in entry['tables']:
            _put(ws, row, 1, '', fill=_HEAD)
            for col, text in enumerate(columns, 2):
                _put(ws, row, col, text, bold=True, fill=_HEAD, align=_CENTER)
            _put(ws, row, len(columns) + 2, 'Percentage', bold=True, fill=_HEAD, align=_CENTER)
            widest = max(widest, len(columns) + 2)
            row += 1
            for item in rows:
                _put(ws, row, 1, item['text'], align=_WRAP)
                for col, count in enumerate(item['counts'], 2):
                    _put(ws, row, col, count)
                _put(ws, row, len(columns) + 2, item['percent'], pct=True)
                row += 1
            row += 1
        _put(ws, row, 1, 'No. of Students', bold=True)
        _put(ws, row, 2, entry['students'], bold=True)
        _put(ws, row, 3, 'Average', bold=True)
        _put(ws, row, 4, entry['average'], bold=True, pct=True)
        row += 2
        if entry['comments']:
            _put(ws, row, 1, f"Suggestions ({len(entry['comments'])})", bold=True, fill=_HEAD)
            row += 1
            for number, comment in enumerate(entry['comments'], 1):
                _put(ws, row, 1, f'{number}. {comment}', align=_WRAP)
                row += 1
        else:
            _put(ws, row, 1, 'Suggestions: No written comments.')
            row += 1
        row += 2
    if not report['entries']:
        _put(ws, 1, 1, 'No closed feedback forms to report.')
    _widths(ws, (46,) + (14,) * (widest - 1))


def _bytes(wb):
    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def build_average_xlsx(*reports):
    wb = Workbook()
    ws = wb.active
    ws.title = 'Overall averages'
    _averages_sheet(ws, reports)
    return _bytes(wb)


def build_reports_xlsx(reports, with_average=False):
    wb = Workbook()
    first = wb.active
    used = set()
    if with_average:
        first.title = 'Overall averages'
        used.add('overall averages')
        _averages_sheet(first, reports)
    for number, report in enumerate(reports, 1):
        ws = first if (number == 1 and not with_average) else wb.create_sheet()
        ws.title = _sheet_name(report, used, number)
        _teacher_sheet(ws, report)
    if not reports and not with_average:
        first.title = 'Teacher reports'
        _put(first, 1, 1, 'No closed feedback forms to report.')
    return _bytes(wb)


def build_assignments_xlsx(rows):
    """One row per session, keeping multiple Second Faculty codes and names aligned."""
    from itertools import groupby

    book = Workbook()
    sheet = book.active
    sheet.title = 'Active assignments'
    sheet.append(['Academic year', 'Department', 'Semester', 'Timetable', 'Period',
                  'Course code', 'Course name', 'Theory Faculty ID', 'Theory Faculty name',
                  'Lab', 'Course type', 'Second Faculty IDs', 'Second Faculty names', 'Room'])
    for cell in sheet[1]:
        cell.font = Font(bold=True, color='FFFFFF')
        cell.fill = PatternFill('solid', fgColor='00549F')
    sheet.row_dimensions[1].height = 24
    for i, width in enumerate((19, 18, 14, 20, 12, 18, 42, 22, 32, 20, 16, 25, 48, 16), 1):
        sheet.column_dimensions[get_column_letter(i)].width = width
    for row_number, (_, group) in enumerate(groupby(rows, key=lambda r: r['id']), 2):
        session = list(group)
        r = session[0]
        second = {s['second_code']: s['second_name'] or '' for s in session if s['second_code']}
        lab = {'available': 'YES', 'none': 'NO'}.get(r['lab_status'], 'Not configured')
        values = [r['academic_year'], r['department'], r['semester'], r['timetable'],
                  r['period_no'], r['subject_code'], r['subject_name'], r['emp_code'],
                  r['teacher'], lab, r['course_type'], '; '.join(second),
                  '; '.join(second.values()), r['room']]
        for column, value in enumerate(values, 1):
            _put(sheet, row_number, column, value)
    sheet.freeze_panes = 'E2'
    sheet.auto_filter.ref = sheet.dimensions
    output = BytesIO()
    book.save(output)
    return output.getvalue()


def xlsx_response(data, name):
    from flask import Response
    safe = re.sub(r'[^A-Za-z0-9_-]+', '_', name) or 'teacher_reports'
    return Response(data, mimetype=_XLSX, headers={
        'Content-Disposition': f'attachment; filename={safe}.xlsx',
        'Cache-Control': 'no-store'})
