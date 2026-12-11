"""HOD-level downloads hold only the phases the Dean has published."""
from feedback_system import summary_excel
from test_teacher_report import _form, app, data  # noqa: F401


def test_excel_summary_leaves_out_unpublished_phases(app, data):  # noqa: F811
    with app.app_context():
        from feedback_system import db
        db.execute("UPDATE feedback_forms SET phase='phase1'")
        first = db.query("SELECT id FROM feedback_forms WHERE status='closed' "
                         'AND branch_id=? ORDER BY id LIMIT 1', (data['a'],), one=True)['id']
        db.execute("UPDATE feedback_forms SET phase='phase2' WHERE id<>? AND branch_id=?",
                   (first, data['a']))
        ids = [data['a']]
        only_one = {data['a']: {'phase1'}}
        assert summary_excel.available_reports(ids, {}) == []
        offered = summary_excel.available_reports(ids, only_one)
        assert {r['phase'] for r in offered} == {'phase1'}
        assert {'phase2', 'both'} <= {r['phase'] for r in summary_excel.available_reports(ids)}
        hidden = dict(offered[0], phase='phase2')
        assert summary_excel.summary_rows(ids, hidden, releases=only_one) == {}
        assert summary_excel.summary_rows(ids, hidden)      # the Dean still sees it


def test_teacher_link_gives_nothing_before_the_dean_publishes(app, data):  # noqa: F811
    from feedback_system import db, teacher_report
    from helpers import token_from
    with app.app_context():
        db.execute('DELETE FROM dean_hod_phase_releases')
        db.execute('DELETE FROM dean_hod_releases')
        teacher_report.set_download_enabled([data['a']], True)
        code = teacher_report.teacher_code(data['t'], 'E100', [data['a']])
    client = app.test_client()
    r = client.post('/teacher-report', data={
        '_csrf': token_from(client, '/teacher-report'), 'emp_code': 'E100', 'access_code': code})
    assert r.status_code == 403 and 'not published yet' in r.get_data(as_text=True)
