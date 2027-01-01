"""Admin teacher creation and combined imports, committed as one batch."""
import io
import secrets
from zipfile import ZipFile

from openpyxl import load_workbook

from . import db, mailer, photos
from .security import hash_password, insert_audit


class InvalidWorkbook(ValueError):
    pass


def read_teachers(raw, *, combined=False):
    with ZipFile(io.BytesIO(raw)) as archive:
        if sum(entry.file_size for entry in archive.infolist()) > 64 * 1024 * 1024:
            raise InvalidWorkbook('Workbook too large. Split the teachers across smaller files.')
    book = load_workbook(io.BytesIO(raw), keep_links=False)
    if len(book.worksheets) != 1:
        raise InvalidWorkbook('Use one worksheet per upload.')
    sheet = book.worksheets[0]
    if sheet.max_row > 5001 or sheet.max_column > 6:
        raise InvalidWorkbook('Use the six template columns and up to 5,000 teacher rows.')
    # Sheets downloaded before the heading said "(optional)" still use plain "Photo".
    headings = tuple('Photo (optional)' if c.value == 'Photo' else c.value for c in sheet[1])
    if headings != photos.EMPLOYEE_COLUMNS:
        raise InvalidWorkbook('Use the column headings from the downloaded template.')
    images = photos._incell_images(raw).get(sheet.title, {})
    for image in sheet._images:
        anchor = image.anchor._from
        row = anchor.row + 1
        if anchor.col != 3 or row in images or row < 2:
            raise InvalidWorkbook(f'Row {row}: place one photo in the Photo column.')
        images[row] = image._data()

    records = []
    codes, emails = set(), set()
    for n, cells in enumerate(sheet.iter_rows(min_row=2, max_col=6), 2):
        _, emp, name, photo, designation, email = [
            str(c.value).strip() if c.value is not None else '' for c in cells]
        picture = images.pop(n, None)
        if not any((emp, name, photo, designation, email, picture)):
            continue
        code = photos.normalize_emp(emp)
        address = mailer.clean_email(email).lower()
        if not code or (not combined and not name) or len(name) > 120 or len(designation) > 120:
            raise InvalidWorkbook(f'Row {n}: check employee ID, name and designation.')
        if (email or not combined) and (not address or photos._example_address(address)):
            raise InvalidWorkbook(f'Row {n}: enter a valid official email.')
        if code in codes or (address and address in emails):
            raise InvalidWorkbook(f'Row {n}: duplicate employee ID or email in this file.')
        codes.add(code)
        emails.add(address)
        if picture:
            ok, msg, data, mime, ext = photos.validate_and_process(
                picture, max_bytes=photos.teacher_photo_max_kb() * 1024)
            if not ok:
                raise InvalidWorkbook(f'Row {n}: {msg}')
            picture = (f'employee_photos/{code}.{ext}', mime, data, len(data))
        records.append((n, code, name, designation, address, picture))
    if images or not records:
        raise InvalidWorkbook('Add a teacher on each photo row and include at least one teacher.')
    return records


def _update_teacher(conn, teacher, record, actor_id, overwrite, update_emails):
    n, code, _, designation, email, picture = record
    uid = teacher['id']
    changed = False
    if designation and designation != teacher['designation']:
        conn.execute('UPDATE users SET designation=? WHERE id=?', (designation, uid))
        changed = True
    previous = mailer.clean_email(teacher['email'] or '').lower()
    if email and email != previous and (not previous or photos._example_address(previous) or update_emails):
        if photos._email_in_use(email, uid):
            raise InvalidWorkbook(f'Row {n}: email belongs to another account.')
        photos.change_email_in_transaction(conn, uid, email)
        insert_audit(conn, 'employee.email_changed', 'users', uid)
        changed = True
    if picture and (overwrite or not photos.has_any_photo(code)):
        photos.store_validated_photo(conn, code, picture, actor_id)
        changed = True
    return changed


def import_teachers(records, actor_id, *, combined=False, overwrite=False, update_emails=False):
    conn = db.get_db()
    accounts, pictures = [], []
    skipped = updated = 0
    try:
        owners, teachers = set(), {}
        accounts_by_code = {}
        emails = set()
        for u in conn.execute('SELECT id, role, username, emp_code, email, designation, is_active FROM users'):
            if u['role'] == 'teacher' and u['emp_code']:
                teachers[u['emp_code'].strip().upper()] = u
            for key in (u['username'], u['emp_code']):
                if key:
                    owners.add(key.strip().upper())
                    accounts_by_code.setdefault(key.strip().upper(), {})[u['id']] = u
            if u['email']:
                emails.add(u['email'].strip().lower())
        stored = {row['emp_code'] for row in conn.execute('SELECT emp_code FROM employee_photos')}
        # Faculty password sign-in is retired. Do not issue a shared password.
        disabled_password = hash_password(secrets.token_urlsafe(32))
        for record in records:
            n, code, name, designation, email, picture = record
            if code in teachers:
                teacher = teachers[code]
                if combined and teacher['is_active'] and _update_teacher(
                        conn, teacher, record, actor_id, overwrite, update_emails):
                    updated += 1
                else:
                    skipped += 1
                continue
            if not name or not email:
                raise InvalidWorkbook(f'Row {n}: a new teacher requires a name and official email.')
            username = code
            if code in owners:
                # An HOD who also teaches gets a second, teaching record with its own class email.
                same = list(accounts_by_code[code].values())
                if not all(u['role'] == 'hod' and u['is_active']
                           and (u['emp_code'] or '').strip().upper() == code for u in same):
                    raise InvalidWorkbook(f'Row {n}: employee ID or email belongs to another account.')
                username = f"teacher:staff:{same[0]['id']}"
                own = {(u['email'] or '').strip().lower() for u in same}
            else:
                own = set()
            if email in emails and email not in own:
                raise InvalidWorkbook(f'Row {n}: employee ID or email belongs to another account.')
            accounts.append((username, code, name, designation, email, disabled_password))
            if picture and code not in stored:
                pictures.append((code, *picture, actor_id))
            elif picture and overwrite:
                photos.store_validated_photo(conn, code, picture, actor_id)
        if accounts:
            conn.executemany("""INSERT INTO users(role, username, emp_code, name, designation, email,
                                 password_hash, teacher_master) VALUES('teacher', ?, ?, ?, ?, ?, ?, 1)""",
                             accounts)
        if pictures:
            # Never replace a previously stored photo. A conflict rolls back the batch.
            conn.executemany("""INSERT INTO employee_photos
                (emp_code, filename, mime, data, size_bytes, uploaded_by) VALUES(?,?,?,?,?,?)""",
                             pictures)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return len(accounts), updated, skipped
