from collections import OrderedDict
from hashlib import sha256
import re
from threading import Lock
from time import monotonic

from app.access_models import Permission
from app.services import access, chat_grounding, chat_history, chat_prompt, chat_search, source_answers, source_relationships, vector_store
from app.services.inference import InferenceCancelled, inference_slot
from app.services.rag import INSUFFICIENT


class ChatTimeout(RuntimeError):
    pass


_EMBEDDINGS = OrderedDict()
_CACHE_LOCK = Lock()
_CACHE_SECONDS = 600
_CACHE_CAPACITY = 48


def _remaining(deadline, cancelled):
    if cancelled():
        raise InferenceCancelled()
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise ChatTimeout()
    return remaining


def followup_context(question, history):
    if not history:
        return []
    if re.match(r"^(?:and\b|what about\b|how about\b|(?:why|how|when|where)\??$)", question, re.I):
        return history[-1:]
    if re.search(r"\b(?:that (?:function|route|rule|file|workflow)|same (?:function|route|rule|file)|does it|can it|did it)\b", question,re.I):
        return history[-1:]
    return []


def _plan(connection, profile, project_id, question, model):
    actor = access.verified_profile(connection, profile.id)
    access.require_project_access(connection, actor, project_id, Permission.AI_ASK)
    previous = chat_history.prior_answer(connection, actor, project_id, question)
    if previous:
        return previous, None, [], []
    conversation = (chat_history.owned_conversation(connection, actor, question.conversation_id, project_id=project_id)
                    if question.conversation_id else None)
    repository_ids = question.repository_ids
    if "repository_ids" not in question.model_fields_set and conversation:
        repository_ids = conversation.repository_ids
    snapshots = chat_history.resolve_scope(connection, project_id, model, repository_ids)
    history = chat_history.recent_questions(connection, question.conversation_id)
    return None, repository_ids, snapshots, history


def _cached_embedding(ollama, settings, actor_id, project_id, question, deadline, cancelled, timings):
    digest = sha256(question.encode()).digest()
    key = (actor_id, project_id, settings.ollama_base_url, settings.ollama_embed_model,
           settings.ollama_embed_dimensions, settings.ollama_num_ctx, digest)
    with _CACHE_LOCK:
        entry = _EMBEDDINGS.pop(key, None)
        if entry and monotonic() < entry[0]:
            _EMBEDDINGS[key] = entry
            timings["embedding_cache_hit"] = 1
            return entry[1]
    started = monotonic()
    telemetry = {}
    vector, = ollama.embed([question], timeout_seconds=_remaining(deadline, cancelled), telemetry=telemetry)
    timings["question_embedding_seconds"] = monotonic() - started
    timings["embedding_load_seconds"] = telemetry.get("load_duration")
    with _CACHE_LOCK:
        _EMBEDDINGS[key] = (monotonic() + _CACHE_SECONDS, vector)
        if len(_EMBEDDINGS) > _CACHE_CAPACITY:
            _EMBEDDINGS.popitem(last=False)
    return vector


def _add(timings, key, value):
    if value is not None:
        timings[key] = (timings.get(key) or 0.0) + value


def _generate(settings, ollama, question, prompt, evidence, deadline, cancelled, progress, timings, grounding):
    if not evidence:
        return INSUFFICIENT, []
    instructions = chat_prompt.system_prompt(question, evidence.values())
    for attempt in range(2):
        if attempt and deadline - monotonic() < 6:
            break
        attempt_started = monotonic()
        telemetry = {}
        progress("generating")
        timings["generation_attempts"] += 1
        system = instructions
        if attempt:
            system += "\n" + chat_prompt.REPAIR
        size = len(system.encode())
        timings["system_prompt_tokens_estimate"] = (size + 1) // 2
        total_size = size + len(prompt.encode())
        timings.update(prompt_utf8_bytes=total_size, estimated_prompt_tokens=(total_size + 1) // 2)
        raw, loaded, tokens = ollama.generate_structured(
            prompt, chat_prompt.FORMAT, system=system, max_tokens=settings.chat_output_tokens,
            context=settings.chat_context, timeout_seconds=_remaining(deadline, cancelled),
            temperature=0.1, keep_alive="60s", include_usage=True, telemetry=telemetry,
        )
        _add(timings, "generation_seconds", monotonic() - attempt_started)
        _add(timings, "llm_load_seconds", loaded)
        _add(timings, "prompt_evaluation_seconds", telemetry.get("prompt_eval_duration"))
        _add(timings, "answer_generation_seconds", telemetry.get("eval_duration"))
        timings["ollama_prompt_tokens"] = tokens
        _remaining(deadline, cancelled)
        progress("verifying")
        step = monotonic()
        validated = chat_prompt.validate(raw, evidence, check=grounding.claim_matches, provisional=True)
        _add(timings, "citation_validation_seconds", monotonic() - step)
        accepted = validated is not None and not validated[1] and (
            attempt or not any(item.anchor or item.overview for item in evidence.values())
        )
        if validated and validated[1]:
            review = chat_prompt.review_prompt(question, *validated, settings.chat_context)
            if review:
                started = monotonic()
                verdict, review_load = ollama.generate_structured(
                    review, chat_prompt.REVIEW_FORMAT, system=chat_prompt.REVIEW_SYSTEM, max_tokens=64,
                    context=settings.chat_context, timeout_seconds=_remaining(deadline, cancelled), keep_alive="60s",
                )
                _add(timings, "verification_seconds", monotonic() - started)
                _add(timings, "llm_load_seconds", review_load)
                accepted = chat_prompt.review_passed(verdict)
        if attempt:
            timings["repair_seconds"] = monotonic() - attempt_started
        if accepted:
            return validated
    return INSUFFICIENT, []


def _persist(engine, profile, project_id, question, repositories, inspected, used, answer, sources,
             status, timings, start, deadline, cancelled, progress):
    _remaining(deadline, cancelled)
    progress("saving")
    timings["total_seconds"] = monotonic() - start
    measured = {key: round(value, 3) if type(value) is float else value for key, value in timings.items()}
    persisted = monotonic()
    with engine.begin() as connection:
        response = chat_history.persist_turn(connection, profile, project_id, question, repositories, inspected, used,
                                              (answer, sources, status, measured))
    response.timings.update(persistence_seconds=round(monotonic() - persisted, 3),
                            total_seconds=round(monotonic() - start, 3))
    return response


def ask(engine, shared_engine, settings, ollama, profile, project_id, question, cancelled=lambda: False,
        progress=lambda _stage: None):
    start = monotonic()
    deadline = start + settings.chat_timeout_seconds
    timings = {
        "context_limit_tokens": settings.chat_context, "inference_wait_seconds": 0.0,
        "generation_attempts": 0, "lexical_retrieval_seconds": 0.0, "hybrid_retrieval_seconds": 0.0,
        "embedding_cache_hit": 0, "embedding_skipped": 0, "question_embedding_seconds": 0.0, "embedding_load_seconds": None,
        "generation_seconds": 0.0, "verification_seconds": 0.0, "citation_validation_seconds": 0.0,
        "llm_load_seconds": None, "prompt_evaluation_seconds": None, "answer_generation_seconds": None,
        "repair_seconds": 0.0, "ollama_prompt_tokens": None,
        "source_extraction_seconds": 0.0, "deterministic_answer": 0, "hybrid_retrieval_used": 0,
    }
    progress("preparing")
    with engine.begin() as connection:
        prior, repositories, snapshots, history = _plan(connection, profile, project_id, question, settings.ollama_embed_model)
        if prior:
            return prior
        if snapshots:
            step = monotonic()
            history = followup_context(question.question, history)
            contextual = "\n".join([question.question, *(entry[:200] for entry in history)])
            kind = source_answers.mode(contextual)
            intent = chat_search.intent_for(contextual, len(snapshots))
            timings.update(classification_seconds=monotonic()-step, history_questions_used=len(history))
            progress("retrieving")
            step = monotonic()
            found = chat_search.search(connection, project_id, snapshots, intent, settings.chat_top_k,
                                       settings.chat_min_similarity)
            timings["lexical_retrieval_seconds"] = monotonic() - step
            timings["exact_source_selected"] = int(found.method == "exact_source")
            timings["candidate_windows"] = len(found.matches)
            traced = None
            if kind and len(snapshots) == 1:
                expand = kind in {"workflow","rules"} or not chat_grounding.Grounding().answer(
                    question.question, found.matches, len(snapshots)) or (
                    kind=="error" and re.search(r"\bvalidation fails\b",question.question,re.I))
                if expand:
                    step = monotonic()
                    graph = source_relationships.load(connection, project_id, snapshots[0], settings)
                    timings["source_lookup_seconds"] = monotonic()-step
                    step = monotonic()
                    traced = source_answers.answer(graph, contextual if history else question.question, settings, kind)
                    timings["source_relationship_seconds"] = monotonic()-step
    if not snapshots:
        return _persist(engine, profile, project_id, question, repositories, [], [],
                        "Analyze a connected repository in this project before asking a question.", [],
                        "no_analysis", timings, start, deadline, cancelled, progress)

    inspected = [item.id for item in snapshots]
    grounding = chat_grounding.Grounding()

    def source_answer(matches, resolved=None):
        step = monotonic()
        result = resolved or grounding.answer(question.question, matches, len(snapshots))
        timings["source_extraction_seconds"] += monotonic() - step
        if result is None:
            return None
        progress("verifying")
        answer, sources = result
        used = list(dict.fromkeys(source.snapshot_id for source in sources))
        timings["deterministic_answer"] = 1
        timings["relationship_answer"] = int(resolved is not None)
        timings["retrieval_seconds"] = (timings["lexical_retrieval_seconds"] + timings["hybrid_retrieval_seconds"]
                                        + timings.get("source_lookup_seconds",0))
        return _persist(engine, profile, project_id, question, repositories, inspected, used,
                        answer, sources, "answered", timings, start, deadline, cancelled, progress)

    timings["embedding_skipped"] = 1
    if result := source_answer(found.matches,traced):
        return result
    progress("waiting")
    with inference_slot(shared_engine, min(settings.inference_wait_seconds, _remaining(deadline, cancelled)), cancelled) as wait:
        timings["inference_wait_seconds"] = wait
        with engine.begin() as connection:
            actor = access.verified_profile(connection, profile.id)
            access.require_project_access(connection, actor, project_id, Permission.AI_ASK)
            prior = chat_history.prior_answer(connection, actor, project_id, question)
            if prior:
                return prior
            current = vector_store.project_snapshots(connection, project_id, snapshot_ids=inspected)
            if {item.id for item in current} != set(inspected):
                raise access.AccessConflict("Source access changed while waiting. Try again.")
        if found.method == "needs_embedding":
            timings.update(hybrid_retrieval_used=1, embedding_skipped=0)
            progress("embedding")
            vector = _cached_embedding(ollama, settings, profile.id, project_id, contextual, deadline, cancelled, timings)
            progress("retrieving")
            step = monotonic()
            with engine.connect() as connection:
                found = chat_search.search(connection, project_id, snapshots, intent, settings.chat_top_k,
                                           settings.chat_min_similarity, vector)
            timings["hybrid_retrieval_seconds"] = monotonic() - step
            if result := source_answer(found.matches):
                return result
        timings["retrieval_seconds"] = timings["lexical_retrieval_seconds"] + timings["hybrid_retrieval_seconds"]
        step = monotonic()
        prompt, evidence, prompt_size = chat_prompt.build_prompt(
            question.question, history, found.matches, settings.chat_context, settings.chat_output_tokens, timings,
            grounding.prompt_facts)
        if not prompt:
            raise chat_history.ChatInputError("Shorten the question to leave room for source evidence.")
        timings.update(context_preparation_seconds=monotonic() - step, prompt_utf8_bytes=prompt_size,
                       estimated_prompt_tokens=(prompt_size + 1) // 2, evidence_blocks=len(evidence),
                       discarded_windows=max(0,len(found.matches)-len(evidence)))
        answer, sources = _generate(settings, ollama, question.question, prompt, evidence,
                                    deadline, cancelled, progress, timings, grounding)
        used = list(dict.fromkeys(item.snapshot.id for item in evidence.values()))
        status = "answered" if sources else "insufficient"
        return _persist(engine, profile, project_id, question, repositories, inspected, used,
                        answer, sources, status, timings, start, deadline, cancelled, progress)
