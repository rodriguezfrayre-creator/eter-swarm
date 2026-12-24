import json
import sqlite3

import fairy_corner_api as corner
import server


def test_empty_snapshot(tmp_path):
    snapshot = corner.build_fairy_corner_snapshot(tmp_path)
    assert snapshot['diary'] == []
    assert snapshot['learning'] == {'lessons': [], 'concepts': [], 'concept_links': []}
    assert snapshot['training']['progress_percent'] == 0
    assert snapshot['watch_along']['enabled'] is False
    assert list(tmp_path.iterdir()) == []


def test_snapshot_reads_available_data_and_handles_corruption(tmp_path):
    (tmp_path / 'fairy_character.json').write_text(json.dumps({'name': 'Fairy', 'voice': {'voice_id': 'test'}, 'secret': 'hidden'}))
    (tmp_path / 'fairy_mood.json').write_text('{broken')
    (tmp_path / 'fairy_memory_blocks.json').write_text(json.dumps({'active_obsessions': ['sonido']}))
    (tmp_path / 'fairy_diary.jsonl').write_text('\n'.join(json.dumps({'entry': i}) for i in range(12)) + '\ninvalid\n')
    (tmp_path / 'fairy_learning_corpus.jsonl').write_text('{}\n{}\ninvalid\n')
    (tmp_path / 'fairy_dpo_pairs.jsonl').write_text('{}\n')
    with sqlite3.connect(tmp_path / 'fairy_learning.db') as db:
        db.execute('CREATE TABLE concepts (id INTEGER, name TEXT)')
        db.execute("INSERT INTO concepts VALUES (1, 'música')")
    with sqlite3.connect(tmp_path / 'fairy_bitemporal.db') as db:
        db.execute('CREATE TABLE beliefs (id INTEGER, content TEXT, valid_to TEXT)')
        db.executemany('INSERT INTO beliefs VALUES (?, ?, ?)', [(1, 'actual', None), (2, 'anterior', '2025')])
    snapshot = corner.build_fairy_corner_snapshot(tmp_path)
    assert snapshot['character']['name'] == 'Fairy' and 'secret' not in snapshot['character']
    assert snapshot['mood'] == {}
    assert snapshot['memory_blocks']['active_obsessions'] == ['sonido']
    assert [e['entry'] for e in snapshot['diary']] == list(range(2, 12))
    assert snapshot['learning']['concepts'][0]['name'] == 'música'
    assert snapshot['bitemporal']['active_beliefs'][0]['content'] == 'actual'
    assert snapshot['bitemporal']['recent_changes'][0]['content'] == 'anterior'
    assert snapshot['training'] == {'samples': 2, 'dpo_pairs': 1, 'min_recommended': 120, 'progress_percent': 1.7}


def test_endpoints_and_watch_state(tmp_path, monkeypatch):
    monkeypatch.setattr(server, 'CONFIG_ROOT', tmp_path)
    routes = {(route.path, method): route.endpoint for route in server.app.routes if hasattr(route, 'methods') for method in route.methods}
    assert not any(path.startswith("/api/fairy/") for path, method in routes)
    get = lambda: corner.build_fairy_corner_snapshot(tmp_path)
    post = lambda **kw: corner.update_watch_along_state(config_dir=tmp_path, **kw)
    assert get()['watch_along']['enabled'] is False
    assert post(enabled=True, send_voice=True) == {'enabled': True, 'send_voice': True}
    assert post(enabled=False)['send_voice'] is True
    assert get()['watch_along'] == {'enabled': False, 'send_voice': True}


def test_studio_snapshot_and_missing_files(tmp_path):
    empty = corner.build_fairy_corner_snapshot(tmp_path)
    assert (empty['feed'], empty['creations'], empty['curriculum'], empty['skills_count']) == ([], [], {}, 0)
    (tmp_path / 'fairy_feed.jsonl').write_text('\n'.join(json.dumps({'id': str(i)}) for i in range(25)) + '\nmalformed\n')
    creations = tmp_path / 'fairy_creations'
    creations.mkdir()
    (creations / 'luna.md').write_text('---\ntitle: Luna\nkind: relato\n---\n# Luna\nUna historia.')
    (tmp_path / 'fairy_curriculum.json').write_text(json.dumps({'active_goals': ['Crear']}))
    (tmp_path / 'fairy_skills').mkdir()
    (tmp_path / 'fairy_skills/index.json').write_text(json.dumps({'skills': [{'name': 'uno'}, {'name': 'dos'}]}))
    snapshot = corner.build_fairy_corner_snapshot(tmp_path)
    assert [p['id'] for p in snapshot['feed']] == [str(i) for i in range(24, 4, -1)]
    assert snapshot['creations'][0]['slug'] == 'luna'
    assert snapshot['creations'][0]['title'] == 'Luna'
    assert snapshot['creations'][0]['kind'] == 'relato'
    assert snapshot['creations'][0]['excerpt'] == 'Una historia.'
    assert '# Luna' in snapshot['creations'][0]['content']
    assert snapshot['creations'][0]['updated_at']
    assert snapshot['curriculum']['active_goals'] == ['Crear']
    assert snapshot['skills_count'] == 2


def test_comment_endpoint(tmp_path, monkeypatch):
    import pytest
    monkeypatch.setattr(server, 'CONFIG_ROOT', tmp_path)
    feed = tmp_path / 'fairy_feed.jsonl'
    feed.write_text('{bad}\n' + json.dumps({'id': 'p1', 'text': 'Hola'}) + '\n')
    assert not any(route.path.startswith("/api/fairy/feed") for route in server.app.routes)
    result = corner.add_feed_comment("p1", "  Qué bonito  ", config_dir=tmp_path)
    comment = result['comments'][0]
    assert comment['author'] == 'Eter' and comment['text'] == 'Qué bonito' and comment['created_at']
    assert feed.read_text().startswith('{bad}\n')
    assert corner.build_fairy_corner_snapshot(tmp_path)['feed'][0]['comments'] == [comment]
    with pytest.raises(KeyError):
        corner.add_feed_comment("missing","hola",config_dir=tmp_path)
    with pytest.raises(ValueError):
        corner.add_feed_comment("p1","   ",config_dir=tmp_path)
