"""Score band cards say whether a result is Theory, Lab or Second Faculty."""
from flask import render_template_string

from feedback_system import create_app


def test_band_cards_show_category():
    app = create_app({'TESTING': True})
    rows = [{'category': c, 'overall_score': 80.0, 'form_id': i, 'teacher_name': 'T'}
            for i, c in enumerate(('main', 'lab', 'second'), 1)]
    band = {'key': 'b', 'label': 'Below 90%', 'count': 3, 'rows': rows, 'teacher_groups': None}
    with app.test_request_context('/hod/'):
        html = render_template_string(
            "{% from '_hod_bands.html' import hod_bands with context %}"
            "{{ hod_bands([band], '', '', {'b': ''}, False) }}", band=band)
    for label in ('· Theory', '· Lab', '· Second Faculty'):
        assert label in html
