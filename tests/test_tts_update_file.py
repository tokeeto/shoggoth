"""Updating an existing TTS file: cards it doesn't contain go to an "unused cards"
file, and publishing points both files at the uploaded images."""
import json
from types import SimpleNamespace

import shoggoth
from shoggoth import files, tts_lib, tts_sync
from shoggoth.project import Project
from shoggoth.ui.cloud.publish_dialog import PublishProgressDialog

from conftest import card_data, project_data


def _setup(tmp_path, monkeypatch):
    project = Project(str(tmp_path / 'project.shoggoth'), project_data(cards=[
        card_data('old', 'Old', front={'type': 'asset'}, back={'type': 'player'}),
        card_data('new', 'New', front={'type': 'asset'}, back={'type': 'player'}),
    ]))
    monkeypatch.setattr(shoggoth, 'app', SimpleNamespace(current_project=project), raising=False)
    monkeypatch.setattr(files, 'tts_dir', None)
    cards = {card.id: card for card in project.cards}
    existing = tmp_path / 'existing.json'
    existing.write_text(json.dumps(
        {'ObjectStates': [tts_lib.card_to_tts(cards['old'], 1, tmp_path)]}), encoding='utf-8')
    return cards, existing


def _face_urls(path):
    urls = []

    def walk(objects):
        for obj in objects:
            urls.extend(deck['FaceURL'] for deck in obj.get('CustomDeck', {}).values())
            walk(obj.get('ContainedObjects', []))
    walk(json.loads(path.read_text(encoding='utf-8'))['ObjectStates'])
    return urls


def test_publishing_rewrites_the_unused_cards_file_too(tmp_path, monkeypatch):
    cards, existing = _setup(tmp_path, monkeypatch)
    _status, unused = tts_lib.update_file(list(cards.values()), tmp_path, str(existing), True)
    local = _face_urls(existing) + _face_urls(unused)
    assert len(set(local)) == 2 and all(url.startswith('file:///') for url in local)

    uploaded = {url.removeprefix('file:///'): f'https://cloud.example/{i}' for i, url in enumerate(local)}
    dialog = SimpleNamespace(
        tts_result={'wrapper_path': str(existing), 'unused_path': str(unused), 'sync': False},
        _rewrite_tts_file=PublishProgressDialog._rewrite_tts_file,
    )
    PublishProgressDialog._rewrite_tts_urls(dialog, uploaded)

    assert _face_urls(existing) == ['https://cloud.example/0']
    assert set(_face_urls(unused)) == {'https://cloud.example/1'}


def test_no_unused_file_when_every_card_is_found(tmp_path, monkeypatch):
    cards, existing = _setup(tmp_path, monkeypatch)
    assert tts_lib.update_file([cards['old']], tmp_path, str(existing), True) == (0, None)


def test_updating_without_images_keeps_the_card_id_with_its_deck(tmp_path, monkeypatch):
    """CardID is <CustomDeck key> * 100 + position: the two only work together."""
    cards, existing = _setup(tmp_path, monkeypatch)
    before = tts_lib.card_to_tts(cards['old'], 7, tmp_path)
    before['Nickname'] = 'Outdated'
    existing.write_text(json.dumps({'ObjectStates': [before]}), encoding='utf-8')

    tts_lib.update_file([cards['new'], cards['old']], tmp_path, str(existing), False)

    after = json.loads(existing.read_text(encoding='utf-8'))['ObjectStates'][0]
    assert after['Nickname'] == 'Old'
    assert after['CardID'] == 700 and list(after['CustomDeck']) == ['7']


def test_urls_are_rewritten_in_alternate_states():
    state = {'CustomDeck': {'1': {'FaceURL': 'file:///a.webp', 'BackURL': 'file:///b.webp'}}}
    wrapper = {'ObjectStates': [{'ContainedObjects': [{'States': {'2': state}}]}]}
    assert tts_sync.rewrite_urls(wrapper, {'a.webp': 'https://c/a', 'b.webp': 'https://c/b'}) == 2
    assert state['CustomDeck']['1'] == {'FaceURL': 'https://c/a', 'BackURL': 'https://c/b'}
