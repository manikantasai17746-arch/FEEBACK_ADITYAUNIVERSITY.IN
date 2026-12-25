from feedback_system.mailer import clean_email


def test_hidden_marks_and_spaces_are_removed():
    for raw in ('\u200ea@example.com', 'a@example.com\u200e', ' \u200ea@example.com\u200e ',
                '\xa0a@example.com\ufeff'):
        assert clean_email(raw) == 'a@example.com'


def test_two_addresses_in_one_cell_are_still_rejected():
    assert clean_email('a@example.com\nb@example.com') == ''
