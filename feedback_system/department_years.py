"""Study-year ownership. Each cohort keeps an independent branch permission boundary."""
from . import db, semester_lifecycle

MAX_STUDY_YEARS = 6          # programmes of 4, 5 or 6 years; Deans tick the years they need
_YEARS = tuple(str(n) for n in range(1, MAX_STUDY_YEARS + 1))


def last_semester(branch_id):
    """Final semester a class in this department can reach (8 unless it has later years)."""
    row = db.query('SELECT MAX(study_year) AS m FROM department_years WHERE branch_id=?',
                   (branch_id,), one=True)
    return max(8, 2 * (row['m'] or 0)) if row else 8


def parse(value):
    values = value.replace(',', '|').split('|') if value else []
    if any(x.strip() not in _YEARS for x in values):
        raise ValueError(f'Choose years 1 to {MAX_STUDY_YEARS}, separated by |.')
    return sorted({int(x) for x in values})


def parse_by_code(value, codes):
    """{code: [years]}.  "2|3" applies to every code; "BCA:1;MCA:2|3" is per department."""
    value = (value or '').strip()
    if ':' not in value:
        years = parse(value)
        return {c: years for c in codes}
    result = {c: [] for c in codes}
    for part in value.split(';'):
        if not part.strip():
            continue
        code, _, ys = part.partition(':')
        code = code.strip().upper()
        if code not in result:
            raise ValueError(f'Years given for {code}, which is not one of the departments.')
        result[code] = parse(ys)
    return result


def reserve(conn, code, name, school, uid, years):
    """Caller holds lifecycle lock. Never attach a second school to an existing scope."""
    root = conn.execute('SELECT id, name FROM branches WHERE code=?', (code,)).fetchone()
    if not root:
        bid = root_id = db.insert_id(
            'INSERT INTO branches(code,name,school_code) VALUES(?,?,?)',
            (code, name or code, school['code']))
    else:
        root_id = root['id']
        existing = conn.execute('SELECT * FROM department_years WHERE root_id=?',
                                (root_id,)).fetchall()
        if not existing:
            raise ValueError(f'{code} is not split by year. Its current Dean must assign years first.')
        vacant = [r for r in existing if r['hod_id'] is None and r['dean_id'] == school['dean_id']]
        if vacant and sorted(r['study_year'] for r in vacant) == years:
            bid = vacant[0]['branch_id']
            conn.execute('UPDATE department_years SET hod_id=? WHERE branch_id=? AND hod_id IS NULL',
                         (uid, bid))
            return bid
        if any(r['study_year'] in years for r in existing):
            raise ValueError(f'{code}: one or more selected years are already assigned.')
        if any(r['dean_id'] == school['dean_id'] for r in existing):
            raise ValueError(f'{code}: edit the existing assignment for this Dean.')
        # The internal key is never used as the Excel sheet name.
        key = f"{code}~{school['dean_id']}"
        bid = db.insert_id('INSERT INTO branches(code,name,school_code) VALUES(?,?,?)',
                           (key, root['name'], school['code']))
    save(conn, root_id, bid, school['dean_id'], uid, years)
    return bid


def save(conn, root, bid, dean, hod, years):
    conn.executemany('INSERT INTO department_years(root_id,branch_id,dean_id,hod_id,study_year) '
                     'VALUES(?,?,?,?,?)', [(root, bid, dean, hod, y) for y in years])


def configure(conn, dean, hod, bid, years):
    semester_lifecycle.lock_lifecycle(conn)
    if not years:
        raise ValueError('Select at least one study year.')
    owners = conn.execute("""SELECT user_id FROM user_department_scopes WHERE branch_id=?
        UNION SELECT hod_user_id FROM hod_allocations WHERE branch_id=?""", (bid, bid)).fetchall()
    if {r[0] for r in owners} != {dean, hod} or not conn.execute(
            'SELECT 1 FROM user_department_scopes WHERE user_id=? AND branch_id=?',
            (hod, bid)).fetchone() or {r[0] for r in conn.execute(
                'SELECT dean_user_id FROM dean_hod_assignments WHERE hod_user_id=?', (hod,))} != {dean}:
        raise ValueError('Only a department with one assigned HOD and Dean can be split.')
    assignments = conn.execute('SELECT * FROM department_years WHERE branch_id=?', (bid,)).fetchall()
    if any(r['dean_id'] != dean or r['hod_id'] != hod for r in assignments):
        raise ValueError('This allocation belongs to another account.')
    root = assignments[0]['root_id'] if assignments else bid
    if conn.execute(f"""SELECT 1 FROM department_years WHERE root_id=? AND branch_id<>?
            AND study_year IN ({','.join('?' * len(years))})""", (root, bid, *years)).fetchone():
        raise ValueError('One or more selected years are already assigned.')
    # Archived terms stay on this branch. Only live work needs a current owner.
    live = conn.execute(f"""
        SELECT s.number, ay.name FROM timetables t
        JOIN semesters s ON s.id=t.semester_id
        LEFT JOIN academic_years ay ON ay.id=t.academic_year_id
        WHERE t.branch_id=? AND t.is_deleted=0
          AND NOT {semester_lifecycle.archived_term_clause('t')}
        UNION
        SELECT s.number, ay.name FROM feedback_forms f
        LEFT JOIN timetables ft ON ft.id=f.timetable_id
        LEFT JOIN semesters s ON s.id=COALESCE(f.semester_id,ft.semester_id)
        LEFT JOIN academic_years ay ON ay.id=COALESCE(f.academic_year_id,ft.academic_year_id)
        WHERE f.branch_id=? AND f.is_deleted=0 AND f.status<>'archived'
          AND (f.status IN ('open','draft') OR
               (NOT {semester_lifecycle.archived_form_clause('f')}
                AND NOT {semester_lifecycle.archived_term_clause('ft')}))
        ORDER BY 1, 2""", (bid, bid)).fetchall()
    for number, academic_year in live:
        if not number:
            raise ValueError('An active form has no semester. Ask Admin to check its assignment.')
        if (number+1)//2 not in years:
            term = f'Semester {number}' + (f' ({academic_year})' if academic_year else '')
            raise ValueError(f'{term} is still active. Archive it first or keep Year {(number+1)//2} selected.')
    conn.execute('DELETE FROM department_years WHERE branch_id=?', (bid,))
    save(conn, root, bid, dean, hod, years)


def describe(branches):
    """Return public sheet names, immutable storage keys and the permitted semesters."""
    if not branches:
        return []
    ids = [b['id'] for b in branches]
    info = {}
    for r in db.query(f"""SELECT y.branch_id, y.study_year, b.code, a.code AS storage
            FROM department_years y JOIN branches a ON a.id=y.branch_id
            JOIN branches b ON b.id=y.root_id WHERE y.branch_id IN ({','.join('?'*len(ids))})
            ORDER BY y.study_year""", tuple(ids)):
        info.setdefault(r['branch_id'], (r['code'], r['storage'], []))[2].append(r['study_year'])
    result = []
    for b in branches:
        public, storage, years = info.get(b['id'], (b['code'], b['code'], []))
        result.append(dict(dict(b), storage=storage, code=public, years=years,
                           semesters=[s for s in range(1, 2 * MAX_STUDY_YEARS + 1) if not years or (s+1)//2 in years]))
    return result


def remap(raw, names, extras, mapping):
    return ([(mapping[d], *rest) for d, *rest in raw],
            {mapping[d]: name for d, name in names.items()},
            {(mapping[d], *key): val for (d, *key), val in extras.items()})


def routes(conn, semester):
    """Map each public code to its single storage branch for this semester."""
    result = {}
    for r in conn.execute("""SELECT root.code, b.code AS storage, y.study_year
                             FROM department_years y JOIN branches root ON root.id=y.root_id
                             JOIN branches b ON b.id=y.branch_id"""):
        result.setdefault(r[0], None)
        result.setdefault(r[1], None)
        if r[2] == (semester + 1)//2:
            result[r[0]] = result[r[1]] = r[1]
    return result
