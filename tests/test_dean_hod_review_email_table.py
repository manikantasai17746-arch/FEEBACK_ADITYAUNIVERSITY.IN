"""Dean to HOD review e-mail: teachers are shown in an organised, escaped table."""
from feedback_system import create_app, dean


def test_teachers_are_grouped_in_a_table():
    app = create_app({'TESTING': True})
    rows = [dict(teacher_user_id=1, teacher_name='A <B>', subject_code='CS1',
                 subject_name='Maths', category=c, overall_score=s)
            for c, s in (('main', 80.0), ('lab', 76.5))]
    lines = '  - x\n  - y'
    with app.test_request_context():
        html = dean._hod_review_html('S', f'Dear HOD,\n\n{lines}\n\nRegards', lines, rows,
                                     'https://example.test/')
    assert html.count('A &lt;B&gt;') == 1 and 'rowspan="2"' in html
    assert html.index('76.50%') < html.index('80.00%')
    assert 'Dear HOD' in html and 'Regards' in html and '  - x' not in html
