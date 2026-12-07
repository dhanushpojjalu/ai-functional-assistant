from uuid import uuid4

from app.config import Settings
from app.services import chat, chat_facts, chat_prompt, impact, source_answers, source_relationships
from app.services.vector_store import Snapshot


def graph(sources):
    snap = Snapshot(uuid4(),uuid4(),"fixture","GITHUB","https://github.com/example/fixture","main","a"*40)
    chunks = {path:[(1,source.count("\n")+1,source)] for path,source in sources.items()}
    return source_relationships.Sources(snap,chunks)


def test_calculation_requirement_traces_existing_helper_and_caller(monkeypatch):
    indexed = graph({
        "rate.py": "def calculate_freight(distance):\n    return distance * 3",
        "service.py": "from rate import calculate_freight\ndef price_order(distance):\n    return calculate_freight(distance)",
    })
    monkeypatch.setattr(impact.source_relationships, "load", lambda *_args: indexed)
    requirement = "Calculate freight using the delivery distance."
    related = impact._related(None, uuid4(), [indexed.snapshot], Settings(), requirement)
    assert {(source.file, kind) for source, _, kind in related} == {
        ("rate.py", "Business rules"),
        ("service.py", "Dependencies and integrations"),
    }


def test_trace_import_alias_and_cycle_and_dynamic_shadowing():
    indexed = graph({
        "core/api.py": 'from .service import load_bill as load\n'
                       'def bill_endpoint():\n    return load()\n'
                       'def dynamic(load):\n    return load()',
        "core/service.py": 'from .api import bill_endpoint\n'
                           'def load_bill():\n    return bill_endpoint()',
    })
    root = indexed.symbols["core/api.py"]["bill_endpoint"]
    dynamic = indexed.symbols["core/api.py"]["dynamic"]
    assert [s.node.name for s in indexed.trace([root],Settings())] == ["bill_endpoint","load_bill"]
    assert indexed.trace([root],Settings(source_trace_depth=0)) == [root]
    assert indexed.trace([root],Settings(source_trace_files=1)) == [root]
    assert indexed.trace([root],Settings(source_trace_symbols=1)) == [root]
    assert not list(indexed.calls(dynamic))


def test_ambiguous_and_incomplete_source_is_unavailable():
    indexed=graph({"api.py": "from pkg import task\ndef endpoint():\n    return task()",
                  "pkg.py":"def task():\n    return 1",
                  "pkg/__init__.py":"def task():\n    return 2"})
    assert list(indexed.calls(indexed.symbols["api.py"]["endpoint"]))[0][1] is None
    assert source_relationships._continuous([(1,2,"one\ntwo"),(2,3,"conflict\nthree")]) is None
    assert source_relationships._continuous([(1,1,"one"),(3,3,"three")]) is None


def test_foreign_previous_topic_is_not_retrieval_evidence():
    assert chat.followup_context("What are the default pagination parameter values?",["Explain punch-out."]) == []
    assert chat.followup_context("What about that endpoint?",["Explain the list endpoint."]) == ["Explain the list endpoint."]


def test_generic_pagination_records_each_route_and_bounds():
    indexed=graph({"api.py":'@router.get("/orders")\ndef list_orders(page=Query(2, ge=1),page_size=Query(17, le=61)):\n    return []\n'
                            '@router.get("/items")\ndef list_items(page_size=Query(23, le=80)):\n    return []'})
    answer,sources=source_answers.answer(indexed,"What are the default pagination parameter values?",Settings(),"parameters")
    for value in ("/orders","/items","`17`","`61`","`23`","`80`"):
        assert value in answer
    assert [source.start_line for source in sources]==[1,4]


def test_duplicate_citation_covers_insert_try_and_exact_error():
    indexed=graph({"service.py":'def create_invoice():\n    try:\n        db.invoices.insert_one({})\n'
                              '    except DuplicateKeyError:\n        raise HTTPException(409, "invoice exists")'})
    item=indexed.window(indexed.symbols["service.py"]["create_invoice"])
    error=next(f for f in chat_facts.extract(item) if f.kind=="error")
    assert (error.start,error.end)==(2,5)
    answer,sources=source_answers.answer(indexed,"What error occurs for a duplicate invoice?",Settings(),"error")
    assert "409" in answer and "invoice exists" in answer
    assert "insert_one" in sources[0].excerpt
    raw='{"claims":[{"kind":"confirmed","source":1,"text":"The operation raises HTTP 409 for a duplicate.","quote":"raise HTTPException(409, \\"invoice exists\\")"}]}'
    _,model_sources=chat_prompt.validate(raw,{1:item},provisional=True)
    assert "insert_one" in model_sources[0].excerpt


def test_explicit_missing_and_repeated_branches_choose_distinct_errors():
    indexed = graph({"ops.py": 'def close_ticket():\n'
                                '    if not owner:\n        raise HTTPException(404,"owner not found")\n'
                                '    if not record:\n        raise HTTPException(404,"no ticket found")\n'
                                '    if already_closed:\n        raise HTTPException(409,"ticket already closed")\n'
                                'def open_ticket():\n    raise HTTPException(422,"ticket invalid")'})
    for question, message in [
        ("What does close_ticket return if no ticket record is found?", "no ticket found"),
        ("What does close_ticket return if no ticket from open_ticket is found?", "no ticket found"),
        ("What status does close_ticket return for a repeated closure?", "ticket already closed"),
    ]:
        answer, refs = source_answers.answer(indexed, question, Settings(), source_answers.mode(question))
        assert message in answer and message in refs[0].excerpt
