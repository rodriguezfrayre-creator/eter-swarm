"""Read-only aggregation for Fairy's corner and its watch-along controls."""
from __future__ import annotations

import fcntl
import json
import os
import sqlite3
import tempfile
from datetime import UTC, datetime
from pathlib import Path


def _root(config_dir: Path | None) -> Path:
    return Path(config_dir) if config_dir is not None else Path.home() / '.config/eter-swarm'


def _json(path: Path, default):
    try:
        with path.open(encoding='utf-8') as stream:
            value = json.load(stream)
        return value if isinstance(value, type(default)) else default
    except (OSError, ValueError, UnicodeError):
        return default


def _jsonl(path: Path) -> list:
    entries = []
    try:
        with path.open(encoding='utf-8') as stream:
            for line in stream:
                try:
                    value = json.loads(line)
                    if isinstance(value, (dict, list, str)):
                        entries.append(value)
                except ValueError:
                    continue
    except (OSError, UnicodeError):
        pass
    return entries


def _table(path: Path, table: str, limit: int = 100) -> list[dict]:
    if not path.is_file():
        return []
    try:
        with sqlite3.connect(f'{path.resolve().as_uri()}?mode=ro', uri=True, timeout=1) as conn:
            conn.row_factory = sqlite3.Row
            # Table names are internal constants, never user input.
            try:
                rows = conn.execute(f'SELECT * FROM "{table}" ORDER BY rowid DESC LIMIT ?', (limit,)).fetchall()[::-1]
            except sqlite3.OperationalError:
                rows = conn.execute(f'SELECT * FROM "{table}" LIMIT ?', (limit,)).fetchall()
            return [{k: (v.hex() if isinstance(v, bytes) else v) for k, v in dict(row).items()} for row in rows]
    except (sqlite3.Error, OSError, ValueError):
        return []


def _creations(root: Path) -> list[dict]:
    pieces = []
    for path in (root / 'fairy_creations').glob('*.md'):
        try:
            content = path.read_text(encoding='utf-8')
            updated = datetime.fromtimestamp(path.stat().st_mtime, UTC).isoformat()
        except (OSError, UnicodeError):
            continue
        body = content
        meta = {}
        if content.startswith('---\n') and '\n---' in content[4:]:
            header, body = content[4:].split('\n---', 1)
            for line in header.splitlines():
                key, sep, value = line.partition(':')
                if sep:
                    meta[key.strip()] = value.strip().strip('"\'')
        lines = [line.strip() for line in body.splitlines() if line.strip()]
        heading = next((line.lstrip('# ').strip() for line in lines if line.startswith('# ')), path.stem)
        excerpt = ' '.join(line for line in lines if not line.startswith('#'))[:200]
        pieces.append({'slug': path.stem, 'title': meta.get('title', heading),
                       'kind': meta.get('kind', meta.get('type', '')), 'excerpt': meta.get('excerpt', excerpt),
                       'updated_at': meta.get('updated_at', updated), 'content': content})
    return sorted(pieces, key=lambda item: item['updated_at'], reverse=True)


def _skills_count(path: Path) -> int:
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError, UnicodeError):
        return 0
    if isinstance(data, list):
        return len(data)
    if isinstance(data, dict):
        skills = data.get('skills', data)
        return len(skills) if isinstance(skills, (list, dict)) else 0
    return 0


def add_feed_comment(post_id: str, text: str, author: str = 'Eter', config_dir: Path | None = None) -> dict:
    text, author = text.strip(), author.strip()
    if not text or not author:
        raise ValueError('El texto y el autor son obligatorios')
    root = _root(config_dir)
    root.mkdir(parents=True, exist_ok=True)
    path = root / 'fairy_feed.jsonl'
    with (root / 'fairy_feed.jsonl.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            lines = path.read_text(encoding='utf-8').splitlines(keepends=True)
        except FileNotFoundError:
            raise KeyError(post_id) from None
        for i, line in enumerate(lines):
            try:
                post = json.loads(line)
            except ValueError:
                continue
            if isinstance(post, dict) and str(post.get('id', '')) == post_id:
                comments = post.get('comments', [])
                if not isinstance(comments, list):
                    raise ValueError('Los comentarios del post no son válidos')
                comment = {'author': author, 'text': text, 'created_at': datetime.now(UTC).isoformat()}
                comments.append(comment)
                post['comments'] = comments
                lines[i] = json.dumps(post, ensure_ascii=False) + ('\n' if line.endswith('\n') else '')
                name = None
                try:
                    with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=root, delete=False) as stream:
                        name = stream.name
                        stream.writelines(lines)
                        stream.flush()
                        os.fsync(stream.fileno())
                    os.replace(name, path)
                finally:
                    if name and os.path.exists(name):
                        os.unlink(name)
                return post
        raise KeyError(post_id)


def build_fairy_corner_snapshot(config_dir: Path | None = None) -> dict:
    root = _root(config_dir)
    character = _json(root / 'fairy_character.json', {})
    memory = _json(root / 'fairy_memory_blocks.json', {})
    learning_db, temporal_db = root / 'fairy_learning.db', root / 'fairy_bitemporal.db'
    beliefs = _table(temporal_db, 'beliefs', 500)
    active = [b for b in beliefs if not any(b.get(k) for k in ('valid_to', 'transaction_to', 'recorded_to', 'superseded_at')) and b.get('active', b.get('is_active', 1)) not in (0, False)]
    changes = _table(temporal_db, 'opinion_changes') or _table(temporal_db, 'belief_changes')
    if not changes:
        changes = [b for b in beliefs if b not in active]
    samples = len(_jsonl(root / 'fairy_learning_corpus.jsonl'))
    return {
        'feed': [entry for entry in _jsonl(root / 'fairy_feed.jsonl') if isinstance(entry, dict)][-20:][::-1],
        'creations': _creations(root),
        'curriculum': _json(root / 'fairy_curriculum.json', {}),
        'skills_count': _skills_count(root / 'fairy_skills/index.json'),
        'character': {k: character.get(k, [] if k in ('adjectives', 'topics_of_interest') else '' if k == 'name' else {}) for k in ('name', 'adjectives', 'topics_of_interest', 'voice')},
        'mood': _json(root / 'fairy_mood.json', {}),
        'memory_blocks': {k: memory.get(k, []) for k in ('active_obsessions', 'open_questions', 'recent_opinions')},
        'diary': _jsonl(root / 'fairy_diary.jsonl')[-10:],
        'learning': {k: _table(learning_db, k) for k in ('lessons', 'concepts', 'concept_links')},
        'bitemporal': {'active_beliefs': active, 'recent_changes': changes[-10:]},
        'training': {'samples': samples, 'dpo_pairs': len(_jsonl(root / 'fairy_dpo_pairs.jsonl')), 'min_recommended': 120, 'progress_percent': min(100, round(samples / 120 * 100, 1))},
        'watch_along': {'enabled': False, 'send_voice': False, **_json(root / 'fairy_watch_along.json', {})},
        'scoreboard': _json(root / 'fairy_games.json', {}),
    }


def update_watch_along_state(enabled: bool, send_voice: bool | None = None, config_dir: Path | None = None) -> dict:
    root = _root(config_dir)
    root.mkdir(parents=True, exist_ok=True)
    path = root / 'fairy_watch_along.json'
    with (root / 'fairy_watch_along.json.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = {'enabled': False, 'send_voice': False, **_json(path, {})}
        state['enabled'] = enabled
        if send_voice is not None:
            state['send_voice'] = send_voice
        name = None
        try:
            with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=root, delete=False) as stream:
                name = stream.name
                json.dump(state, stream, ensure_ascii=False)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(name, path)
        finally:
            if name and os.path.exists(name):
                os.unlink(name)
        return state
