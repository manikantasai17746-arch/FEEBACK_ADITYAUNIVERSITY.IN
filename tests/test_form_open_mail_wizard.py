"""End to end: opening Theory Faculty forms from the HOD wizard e-mails the eligible students.

Uses the real timetable import (like test_hod_feedback_main.py) and no real mail.
"""
import re

import pytest

from feedback_system import db, mailer, services
from helpers import future_deadline
from test_hod_feedback_main import (  # noqa: F401  (fixtures and helpers)
    _a_cse_session, _hod_qset_id, _login_hod, _seed_hod, app, client)


@pytest.fixture
def outbox(app, monkeypatch):
    # The shared fixture reuses the same semester and students across tests.
    with app.app_context():
        db.execute('DELETE FROM form_open_jobs')
        db.execute('DELETE FROM form_open_mail_claims')
    sent = []
    monkeypatch.delenv('MAIL_USER', raising=False)
    monkeypatch.setattr(
        mailer, 'send_email',
        lambda to, subject, text, html=None, *a, **k: sent.append((to, subject, text, html)) or True)
    return sent


def _create(app, client, publish, batch=False):  # noqa: F811
    seed = _seed_hod(app)
    sess = _a_cse_session(app)
    if not sess:
        # Fresh checkouts do not include a student workbook.
        from feedback_system.import_data import import_timetable
        rows = [('CSE', 'TT1', 'CS301', 'Test subject', 'T1', 'Test teacher', 'R1')]
        with app.app_context():
            import_timetable(app, 3, '2026-27', progress=lambda _: None,
                             raw_data=(rows, {'CSE': 'CSE Dept'}, {}))
        sess = _a_cse_session(app)
        assert sess
    with app.app_context():
        db.execute('DELETE FROM user_department_scopes WHERE user_id=?', (seed['hod_id'],))
        db.execute(
            'INSERT INTO user_department_scopes(user_id, branch_id, is_primary) VALUES(?,?,1)',
            (seed['hod_id'], sess['branch_id']))
        db.execute("UPDATE feedback_forms SET is_deleted=1 WHERE session_id=? AND category='main'",
                   (sess['id'],))
        eligible = services.eligible_students(sess['id'])
        for s in eligible:      # a name that could never appear in a mail by accident
            db.execute('UPDATE users SET name=? WHERE id=?', (f'ZQXNAME{s["id"]}', s['id']))
    assert eligible
    qsid = _hod_qset_id(app, seed['hod_id'])
    c = _login_hod(client)
    html = c.get('/hod/feedback/main/create').get_data(as_text=True)
    csrf = re.search(r'name="csrf-token" content="([^"]+)"', html).group(1)
    body = {'session_ids': [sess['id']], 'question_set_id': qsid, 'publish': publish}
    if publish:
        body['deadline_at'] = future_deadline(7)
    if batch:
        return c.post('/hod/feedback/batch/api/create-publish', json={'steps': {'main': body}},
                      headers={'X-CSRF-Token': csrf}), eligible, csrf
    r = c.post('/hod/feedback/main/api/create', json=body, headers={'X-CSRF-Token': csrf})
    return r, eligible


def test_publishing_from_the_wizard_mails_the_eligible_students(app, client, outbox):  # noqa: F811
    r, eligible = _create(app, client, publish=True)
    data = r.get_json()
    assert r.status_code == 200 and data['created'][0]['published'], data
    assert data['mail']['status'] == 'ok'
    assert data['mail']['recipients'] == data['mail']['sent'] == len(outbox) > 0
    assert len(outbox) == len({to for to, *_ in outbox})              # nobody twice
    to, subject, text, html = outbox[0]
    roll = to.split('@')[0].upper()
    assert text.startswith(f'Dear {roll},') and f'Dear {roll},' in html
    assert 'Please submit before' in text
    assert not any('ZQXNAME' in part for m in outbox for part in m)   # roll number, never the name


def test_saving_a_draft_from_the_wizard_mails_nobody(app, client, outbox):  # noqa: F811
    r, _eligible = _create(app, client, publish=False)
    data = r.get_json()
    assert r.status_code == 200 and data['created'][0]['published'] is False
    assert data['mail'] == {}
    assert outbox == []


def test_batch_queues_before_delivery_and_retries(app, client, outbox, monkeypatch):
    from feedback_system import form_open_mail
    response, eligible, csrf = _create(app, client, True, batch=True)
    assert response.json['ok'] and response.json['mail']['status'] == 'queued', response.json
    assert not outbox
    url = '/hod/feedback/batch/api/deliver-opening-mail'
    headers = {'X-CSRF-Token': csrf}
    with app.test_request_context('/'):
        assert form_open_mail.process_queue(-1)['processed'] == 0
    with monkeypatch.context() as patch:
        patch.setattr(mailer, 'send_email', lambda *a, **k: False)
        failed = client.post(url, headers=headers)
        assert failed.json['processed'] == 1 and failed.json['retry_in'] > 0
    with app.app_context():
        db.execute("UPDATE form_open_jobs SET ready_at=0, lease='interrupted'")
        db.execute("""INSERT INTO form_open_mail_claims
                   (student_id, year_id, semester_number, phase, form_id, pending_lease)
                   SELECT e.student_user_id,f.academic_year_id,s.number,COALESCE(NULLIF(f.phase,''),'custom'),f.id,j.lease
                   FROM form_open_jobs j JOIN feedback_forms f ON f.id=j.form_id
                   JOIN semesters s ON s.id=f.semester_id
                   JOIN form_eligible_students e ON e.form_id=f.id LIMIT 1""")
        assert db.query('SELECT pending_lease FROM form_open_mail_claims', one=True)[0] == 'interrupted'
    assert client.post(url, headers=headers).json['retry_in'] is None
    assert client.post(url, headers=headers).json['processed'] == 0
    assert len(outbox) == len(eligible) > 0


def test_worker_skips_closed_batch(app, client, outbox, monkeypatch):
    response, _, _ = _create(app, client, True, batch=True)
    assert response.json['ok']
    fid = response.json['results']['main']['created'][0]['form_id']
    with app.app_context():
        db.execute("UPDATE feedback_forms SET status='closed' WHERE id=?", (fid,))
    monkeypatch.setenv('APP_BASE_URL', 'https://example.test')
    result = app.test_cli_runner().invoke(args=['deliver-opening-mail'])
    assert result.exit_code == 0 and 'Processed 1' in result.output, result.exception
    assert not outbox
