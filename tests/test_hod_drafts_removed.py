"""HODs have no drafts: the last migration soft-deletes the ones they left behind."""
import sqlite3

from feedback_system import schema


def test_migration_soft_deletes_only_hod_drafts():
    version, _desc, statements = next(m for m in schema.MIGRATIONS if m[1].startswith('Remove HOD draft forms'))
    assert version == schema.MIGRATIONS[-1][0] and len(statements) == 1
    conn = sqlite3.connect(':memory:')
    conn.executescript("""
        CREATE TABLE users(id INTEGER PRIMARY KEY, role TEXT);
        CREATE TABLE feedback_forms(id INTEGER PRIMARY KEY, status TEXT, created_by INTEGER,
                                    is_deleted INTEGER DEFAULT 0, deleted_at TEXT);
        INSERT INTO users VALUES (1,'hod'),(2,'admin');
        INSERT INTO feedback_forms(id,status,created_by) VALUES
          (1,'draft',1),(2,'open',1),(3,'draft',2),(4,'closed',1);
    """)
    conn.execute(statements[0])
    rows = {r[0]: (r[1], r[2]) for r in conn.execute(
        'SELECT id, is_deleted, deleted_at IS NOT NULL FROM feedback_forms')}
    assert rows[1] == (1, 1)                       # HOD draft: removed
    assert rows[2] == (0, 0) and rows[4] == (0, 0)  # published forms untouched
    assert rows[3] == (0, 0)                        # an admin's draft is not the HOD's to lose
