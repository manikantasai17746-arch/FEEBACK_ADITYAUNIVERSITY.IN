"""Dean-only anonymous Excel export. Each response belongs to exactly one form."""
import json
from collections import defaultdict
from io import BytesIO
from secrets import SystemRandom

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from . import db, services, semester_lifecycle, teacher_report
from .summary_excel import _add_logo, _lines, _phase_label, _roman, _sheet_title


_HEADER_ROW = 3
_LINE = Side(style='thin', color='000000')
_GRID = Border(left=_LINE, right=_LINE, top=_LINE, bottom=_LINE)
_CENTER = Alignment(horizontal='center', vertical='center', wrap_text=True)
_LEFT = Alignment(horizontal='left', vertical='center', wrap_text=True)
_BODY = Font(name='Times New Roman', size=11)
_HEAD = Font(name='Times New Roman', size=11, bold=True)
_BLUE = PatternFill('solid', fgColor='D9E2F3')


def _sections(branch_ids, types, phases):
    """Use the same ownership and archive rules as Teacher Reports."""
    if not branch_ids:
        return []
    phases = phases or teacher_report.PHASE_KEYS

    def slots(values):
        return ','.join('?' for _ in values)

    return db.query(f"""
        SELECT f.id AS form_id, cs.id AS session_id, b.code AS department,
               COALESCE(ay.name, f.snapshot_academic_year) AS year_name,
               COALESCE(sm.number, f.snapshot_semester) AS semester,
               t.code AS section, f.phase, COALESCE(f.category,'main') AS kind,
               u.id AS faculty_id, u.name AS faculty, u.emp_code,
               COALESCE(NULLIF(f.subject_name,''), f.snapshot_subject_name,
                        cs.subject_name, f.title) AS subject,
               COALESCE(f.subject_code, f.snapshot_subject_code, cs.subject_code) AS code
        FROM feedback_forms f
        JOIN form_sessions fs ON fs.form_id=f.id
        JOIN class_sessions cs ON cs.id=fs.session_id
        JOIN timetables t ON t.id=cs.timetable_id AND t.branch_id=f.branch_id
        JOIN branches b ON b.id=f.branch_id
        LEFT JOIN semesters sm ON sm.id=COALESCE(f.semester_id,t.semester_id)
        LEFT JOIN academic_years ay ON ay.id=COALESCE(f.academic_year_id,t.academic_year_id)
        {services.SFA_JOIN_SQL}
        JOIN users u ON u.id={services.FACULTY_OF_FORM_SQL} AND u.role='teacher'
        WHERE f.is_deleted=0 AND f.status='closed'
          AND NOT {semester_lifecycle.archived_form_clause('f')}
          AND f.branch_id IN ({slots(branch_ids)})
          AND COALESCE(f.category,'main') IN ({slots(types)})
          AND f.phase IN ({slots(phases)})
        ORDER BY b.code, year_name, semester, t.code, u.name, u.id, subject, code, kind, f.phase, f.id
    """, (*branch_ids, *types, *phases))


def _responses(form_ids):
    # Aggregate in SQL so neither legacy submission IDs nor anonymous group
    # tokens leave the database. No student, completion time or order is read.
    slots = ','.join('?' for _ in form_ids)
    aggregate = ('json_agg(json_build_array(a.question_id,a.option_id,a.text_value,a.comment_stars))'
                 if db.using_postgres() else
                 'json_group_array(json_array(a.question_id,a.option_id,a.text_value,a.comment_stars))')
    rows = db.query(f"""
        SELECT a.form_id, a.session_id, {aggregate} AS cells
        FROM feedback_responses a WHERE a.form_id IN ({slots})
        GROUP BY a.form_id, a.session_id, a.response_group
        UNION ALL
        SELECT s.form_id, s.session_id, {aggregate} AS cells
        FROM answers a JOIN submissions s ON s.id=a.submission_id
        WHERE s.form_id IN ({slots})
        GROUP BY s.form_id, s.session_id, a.submission_id
    """, (*form_ids, *form_ids))
    by_session = defaultdict(list)
    for row in rows:
        cells = row['cells']
        by_session[row['form_id'], row['session_id']].append(
            json.loads(cells) if isinstance(cells, str) else cells)
    return by_session


def _questions(form_ids):
    slots = ','.join('?' for _ in form_ids)
    questions, options = defaultdict(dict), {}
    for r in db.query(f"""
        SELECT q.form_id, q.id AS qid, q.text, q.qtype, o.id AS oid, o.label, o.value
        FROM form_questions q LEFT JOIN question_options o ON o.question_id=q.id
        WHERE q.form_id IN ({slots}) ORDER BY q.form_id,q.position,q.id,o.position,o.id
    """, tuple(form_ids)):
        fields = questions[r['form_id']]
        if r['qid'] not in fields:
            title = r['text']
            i = 1
            while title in fields.values():
                i += 1
                title = f"{r['text']} ({i})"
            fields[r['qid']] = title
            if r['qtype'] == 'text':
                fields[(r['qid'], 'stars')] = title + ' — stars (1–5)'
        if r['oid'] is not None:
            label = r['label']
            if r['qtype'] == 'rating' and r['value'] is not None:
                label += f" ({r['value']})"
            options[r['qid'], r['oid']] = label
    return questions, options


def _append(sheet, values, header=False):
    cells = []
    for index, value in enumerate(values, 1):
        if isinstance(value, str):
            value = ILLEGAL_CHARACTERS_RE.sub('', value)
        cell = WriteOnlyCell(sheet, value=value)
        if isinstance(value, str):
            cell.data_type = 's'  # Even formula-like suggestions are literal text.
        cell.alignment = _LEFT if not header and (index in (8, 10) or index > 11) else _CENTER
        cell.font = _HEAD if header else _BODY
        cell.border = _GRID
        if header:
            cell.fill = _BLUE
        cells.append(cell)
    sheet.append(cells)


def _banner(sheet, sections, labels, widths):
    """Match the university summary report, using each sheet's own scope."""
    def distinct(field):
        return sorted({s[field] for s in sections if s[field]})

    departments = ', '.join(distinct('department')).upper()
    semesters = ', '.join(_roman(n) for n in distinct('semester'))
    phases = distinct('phase')
    phase = _phase_label('both' if len(phases) > 1 else phases[0])
    years = ', '.join(distinct('year_name'))
    subtitle = f'{semesters} Sem ' if semesters else ''
    subtitle += f'{phase} Feedback Summary Report'
    if years:
        subtitle += f'({years})'

    last = get_column_letter(len(labels))
    for row in (1, 2):
        sheet.merged_cells.add(f'A{row}:{last}{row}')
    for i, width in enumerate(widths, 1):
        sheet.column_dimensions[get_column_letter(i)].width = width
    height = _add_logo(sheet, widths)
    sheet.row_dimensions[1].height = (height + 12) * .75
    sheet.append([])
    title = WriteOnlyCell(sheet, value=f'DEPARTMENT OF  {departments}\n{subtitle}')
    title.font = Font(name='Times New Roman', bold=True, size=13)
    title.alignment = _CENTER
    sheet.row_dimensions[2].height = max(42, sum(
        _lines(line, sum(widths)) for line in title.value.splitlines()) * 18 + 6)
    sheet.append([title])
    sheet.row_dimensions[_HEADER_ROW].height = max(
        34, max(15 * _lines(label, width) + 5 for label, width in zip(labels, widths)))
    _append(sheet, labels, header=True)


def _merge_details(sheet, runs):
    """Keep the serial number and all answers separate, even for identical ratings."""
    for _, first, last, phases in runs:
        if last > first:
            for column in 'BCDEGHIJK':
                sheet.merged_cells.add(f'{column}{first}:{column}{last}')
        for _, start, end in phases:
            if end > start:
                sheet.merged_cells.add(f'F{start}:F{end}')


def build(branch_ids, types, phases, split=False, merge=True):
    sections = _sections(branch_ids, types, phases)
    ids = list(dict.fromkeys(s['form_id'] for s in sections))
    if not ids:
        return None
    batches = [ids[i:i+150] for i in range(0, len(ids), 150)]
    questions, options = {}, {}
    for batch in batches:
        fields, labels = _questions(batch)
        questions.update(fields)
        options.update(labels)
    headers = ['S.No', 'Department', 'Academic year', 'Semester', 'Section', 'Phase',
               'Feedback type', 'Faculty', 'Employee ID', 'Subject', 'Subject code']
    widths = [9, 18, 17, 13, 20, 14, 18, 30, 16, 34, 18]
    wb = Workbook(write_only=True)
    used, sheets = set(), {}
    shuffle = SystemRandom().shuffle
    by_form = defaultdict(list)
    runs = defaultdict(list)

    def sheet_key(section):
        return (section['faculty_id'], section['subject'], section['kind']) if split else None

    scope = defaultdict(list)
    columns = defaultdict(dict)
    for section in sections:
        scope[sheet_key(section)].append(section)
        columns[sheet_key(section)].update(dict.fromkeys(questions.get(section['form_id'], {}).values()))
        by_form[section['form_id']].append(section)
    for batch in batches:
        answers = _responses(batch)
        for fid in batch:
            for s in by_form[fid]:
                records = answers.get((fid, s['session_id']))
                if not records:
                    continue
                key = sheet_key(s)
                if key not in sheets:
                    title = f"{s['emp_code'] or s['faculty']} - {s['subject']}" if split else 'Raw Report'
                    sheet = wb.create_sheet(_sheet_title(title, used))
                    sheet.freeze_panes = f'B{_HEADER_ROW + 1}'
                    sheet.print_title_rows = f'{_HEADER_ROW}:{_HEADER_ROW}'
                    sheet.sheet_view.showGridLines = False
                    names = list(columns[key])
                    _banner(sheet, scope[key], headers + names, widths + [38] * len(names))
                    sheets[key] = [sheet, names, 0]
                sheet, names, _ = sheets[key]
                if merge:
                    identity = tuple(s[k] for k in (
                        'department', 'year_name', 'semester', 'section', 'kind',
                        'faculty_id', 'subject', 'code'))
                    start = sheets[key][2] + _HEADER_ROW + 1
                    end = start + len(records) - 1
                    groups = runs[key]
                    if not groups or groups[-1][0] != identity:
                        groups.append([identity, start, end, []])
                    groups[-1][2] = end
                    phase_runs = groups[-1][3]
                    if not phase_runs or phase_runs[-1][0] != s['phase']:
                        phase_runs.append([s['phase'], start, end])
                    phase_runs[-1][2] = end
                shuffle(records)
                for record in records:
                    values = defaultdict(list)
                    for qid, oid, text, stars in record:
                        if qid in questions.get(fid, {}):
                            answer = options.get((qid, oid)) if oid is not None else text
                            if answer:
                                values[questions[fid][qid]].append(answer)
                            if stars and (qid, 'stars') in questions[fid]:
                                values[questions[fid][qid, 'stars']].append(str(stars))
                    sheets[key][2] += 1
                    row_number = sheets[key][2] + _HEADER_ROW
                    details = [s['department'], s['year_name'], s['semester'], s['section'],
                               teacher_report.PHASE_NAMES[s['phase']], s['kind'].title(),
                               s['faculty'], s['emp_code'], s['subject'], s['code']]
                    if merge and row_number != groups[-1][1]:
                        details = [None] * len(details)
                        if row_number == phase_runs[-1][1]:
                            details[4] = teacher_report.PHASE_NAMES[s['phase']]
                    _append(sheet, [sheets[key][2]] + details
                            + ['; '.join(values.get(name, [])) for name in names])
    if not sheets:
        return None
    for key, (sheet, names, count) in sheets.items():
        if merge:
            _merge_details(sheet, runs[key])
        else:
            last = get_column_letter(len(headers) + len(names))
            sheet.auto_filter.ref = f'A{_HEADER_ROW}:{last}{count + _HEADER_ROW}'
    output = BytesIO()
    wb.save(output)
    return output.getvalue()
