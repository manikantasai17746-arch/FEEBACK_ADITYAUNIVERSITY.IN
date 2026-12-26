"""The HOD can download the unpublished preview as a PDF."""
from test_hod_feedback_wizard_second_lab import app, client, _csrf  # noqa: F401
from test_hod_feedback_second_and_results import _login_hod, _seed_hod


def test_preview_pdf(app, client):  # noqa: F811
    _seed_hod(app)
    c = _login_hod(client)
    token = _csrf(c.get('/hod/feedback/main/create').get_data(as_text=True))
    row = {'faculty': 'A <B>', 'emp': '1', 'subject': 'CS01', 'subjectName': 'Maths',
           'section': 'Time Table-1', 'eligible': 53}
    res = c.post('/hod/feedback/batch/api/preview-pdf', headers={'X-CSRF-Token': token},
                 json={'groups': [{'title': 'Theory Faculty', 'info': 'Phase 1', 'rows': [row] * 40}]})
    assert res.status_code == 200 and res.data.startswith(b'%PDF')
    assert c.post('/hod/feedback/batch/api/preview-pdf', headers={'X-CSRF-Token': token},
                  json={}).status_code == 400
