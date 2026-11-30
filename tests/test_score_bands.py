"""Teachers-by-score-band: three bands shared by the HOD, Dean, comparison and teacher views."""
import pytest

from feedback_system import analytics, hod


def test_there_are_three_bands_in_order():
    assert [b[0] for b in hod.SCORE_BANDS] == ['low', 'mid', 'high']
    assert [b[1] for b in hod.SCORE_BANDS] == [
        'Below 75% (0 – 74.5%)', 'Below 90% (74.6 – 89.5%)', 'Above 90% (89.6 – 100%)']


@pytest.mark.parametrize('score, key', [
    (0, 'low'), (30, 'low'), (74.0, 'low'), (74.5, 'low'),
    (74.51, 'mid'), (74.6, 'mid'), (80, 'mid'), (89.5, 'mid'),
    (89.51, 'high'), (89.6, 'high'), (95, 'high'), (100, 'high'),
])
def test_score_falls_in_the_right_band(score, key):
    assert analytics.band_for(score)['key'] == key


def test_no_score_has_no_band():
    assert analytics.band_for(None) is None


def test_default_messages_follow_the_new_keys():
    assert hod._default_message_for('low') == hod.DEFAULT_BAND_MESSAGES['low']
    assert hod._default_message_for('mid') == hod.DEFAULT_BAND_MESSAGES['mid']
    assert hod._default_message_for('high') == hod.DEFAULT_BAND_MESSAGES['high']
