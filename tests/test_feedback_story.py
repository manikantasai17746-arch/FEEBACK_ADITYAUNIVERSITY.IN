"""Public feedback explanation on the landing page."""


def test_feedback_story(client):
    response = client.get('/')
    assert response.status_code == 200
    page = response.get_data(as_text=True)
    story = page.split('id="how">', 1)[1].split('</section>', 1)[0]
    scenes = story.split('<svg class="story"')[1:]
    assert len(scenes) == 5
    assert all('aria-hidden="true"' in scene.split('>', 1)[0] for scene in scenes)
    assert '<tspan x="44">17</tspan><tspan x="73">04</tspan><tspan x="102">07</tspan>' in scenes[0]
    assert 'story-toggle' not in story
    assert 'Pause animation' not in story
    assert 'printed report' not in story
    assert 'story-seal' in scenes[1]
    assert 'sends a report to the Dean' in scenes[2]
    for scene, label in zip(scenes, ('anonymous ID', 'Submit your feedback',
                                     'Department report', 'The Dean follows up', 'HODs take action')):
        assert label in scene
