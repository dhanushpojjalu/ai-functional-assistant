import re
from dataclasses import replace
from uuid import uuid4

from app.services import chat_search
from app.services.vector_store import ProjectMatch, Snapshot


def test_explicit_identifier_or_http_method_prioritizes_the_correct_declaration():
    named = chat_search.intent_for("What happens in save_record after punch-in?", 1)
    assert any(re.search(pattern, "def save_record(body):", re.I) for pattern in named.patterns)
    assert not any(re.search(pattern, "def punch_in(body):", re.I) for pattern in named.patterns)
    route = chat_search.intent_for("GET /records in src/api_routes.py", 1)
    assert route.paths == ["src/api_routes.py"]
    assert re.search(route.patterns[0], '@router.get("/records")', re.I)
    assert not re.search(route.patterns[0], '@router.post("/records")', re.I)
    assert not re.search(route.patterns[0], '@router.get("/records/all")', re.I)


def test_neighbor_context_stays_within_the_function_and_same_snapshot_delegation():
    snap = Snapshot(uuid4(), uuid4(), "Fixture", "GITHUB", "https://github.com/example/fixture", "main", "a" * 40)
    seed = ProjectMatch(snap, "service.py", 10, 11, "def save_record(body):\n    if not body:", None, anchor=True)
    patterns = chat_search.intent_for("What does save_record return?", 1).patterns
    item = chat_search._anchor_window(seed, [
        (11, 15, "    if not body:\n        raise ValueError('missing')\n    return body\ndef unrelated():\n    return None"),
    ], patterns)
    assert (item.start, item.end) == (10, 13)
    assert "raise ValueError" in item.content and "unrelated" not in item.content
    delegate = replace(seed, path="router.py", content="def save_record(body):\n    return service.save_record(body)")
    other_repo = replace(delegate, snapshot=replace(snap, id=uuid4()))
    assert chat_search._implementations([delegate, item, other_repo]) == [item, other_repo]


def test_source_window_stops_at_missing_or_conflicting_lines():
    snap = Snapshot(uuid4(), uuid4(), "Fixture", "GITHUB", "https://github.com/example/fixture", "main", "a" * 40)
    seed = ProjectMatch(snap, "service.py", 10, 11, "def save_record(body):\n    write(body)", None, anchor=True)
    patterns = chat_search.intent_for("Explain save_record", 1).patterns
    expanded = chat_search._anchor_window(seed, [(12, 12, "    commit()"), (13, 13, "    return True"),
                                                 (12, 12, "    rollback()"), (15, 15, "    more()")], patterns)
    assert (expanded.start, expanded.end, expanded.content) == (10, 11, seed.content)
