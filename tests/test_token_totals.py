"""Raw Codex conversation counters must not be added again on resume."""
import db


def test_resumes_count_once_without_losing_run_count(tmp_path):
    path = tmp_path / 'usage.db'
    db.init_db(path)
    with db._conn(path) as con:
        con.executemany('''INSERT INTO runs
            (run_id, slot_id, thread_id, model, input_tokens, output_tokens)
            VALUES (?, ?, ?, ?, ?, ?)''', [
            ('a', 5, 'thread', 'gpt-example', 1000, 100),
            ('b', 5, 'thread', 'gpt-example', 3000, 300),
            # Changing models does not reset the conversation counter.
            ('c', 5, 'thread', 'gpt-other', 4000, 350),
            ('error', 5, 'thread', 'gpt-other', 0, 0),
            ('d', 5, 'separate', 'gpt-example', 2000, 200),
            ('e', 5, None, 'gpt-example', 10, 1),
            ('f', 5, None, 'gpt-example', 20, 2),
            # Provider counters and accounts never merge with Codex threads.
            ('g', 7, 'thread', 'opencode-go/example', 500, 50),
            ('h', 7, 'thread', 'opencode-go/example', 600, 60),
            ('i', 4, 'thread', 'gpt-example', 700, 70),
        ])
    assert db.get_slot_totals(path) == {
        5: {'runs': 7, 'input_tokens': 6030, 'output_tokens': 553},
        7: {'runs': 2, 'input_tokens': 1100, 'output_tokens': 110},
        4: {'runs': 1, 'input_tokens': 700, 'output_tokens': 70},
    }
