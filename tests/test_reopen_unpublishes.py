"""Reopening a closed form withdraws the Dean's publication to the HOD."""
from feedback_system import db, services
from feedback_system.hod_release import released_phase_map
from test_dean_band_downloads import app, world  # noqa: F401


def test_reopen_withdraws_results_but_close_does_not(app, world):
    fid = world['forms']['TA1']
    with app.app_context():
        before = db.query('SELECT status, phase, branch_id FROM feedback_forms WHERE id=?',
                          (fid,), one=True)
        branch = before['branch_id']
        db.execute("UPDATE feedback_forms SET phase='phase1', status='closed' WHERE id=?", (fid,))

        def publish():
            db.execute('DELETE FROM dean_hod_phase_releases WHERE branch_id=?', (branch,))
            for phase in ('phase1', 'phase2'):
                db.execute('INSERT INTO dean_hod_phase_releases(branch_id, phase, published_at) '
                           "VALUES(?,?,'2030-01-01T00:00:00')", (branch, phase))

        try:
            publish()
            services.set_form_status(fid, 'closed')
            assert 'phase1' in released_phase_map()[branch]
            services.set_form_status(fid, 'open', preserve_snapshot=True)
            left = released_phase_map().get(branch, set())
            assert 'phase1' not in left and 'phase2' in left
        finally:
            db.execute('DELETE FROM dean_hod_phase_releases WHERE branch_id=?', (branch,))
            db.execute('UPDATE feedback_forms SET phase=?, status=? WHERE id=?',
                       (before['phase'], before['status'], fid))
