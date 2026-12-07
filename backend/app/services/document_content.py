"""Assemble bounded exports exclusively from server-selected evidence."""
import re
from dataclasses import replace

from sqlalchemy import text

from app.chat_models import ChatRepository, Message
from app.document_models import Content, Section
from app.impact_models import SECTIONS
from app.services import access, chat_facts, chat_grounding, chat_history, chat_prompt, chat_search, impact_reports, vector_store
from app.services.chat_history import ChatInputError
from app.services.source import SECRET_CONTENT

REVIEW = "Human review required. Verify claims against the pinned sources before using this document to make changes."
UNSUPPORTED = "Insufficient evidence in the selected snapshots. No complete behavior or workflow can be established."


def check_text(value):
    if SECRET_CONTENT.search(value) or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", value):
        raise ChatInputError("This source contains sensitive or unsupported text and cannot be exported.")


def pins(c, project, ids):
    rows = vector_store.project_snapshots(c, project, snapshot_ids=list(ids)) if ids else []
    if {s.id for s in rows} != set(ids):
        raise access.ResourceNotFound("Document source is unavailable.")
    return rows


def verify_citations(c, snapshots, sections):
    by_id = {s.id: s for s in snapshots}
    checked = {}
    for section in sections:
        for source in section.sources:
            key = (source.snapshot_id, source.file, source.start_line, source.end_line)
            if key not in checked:
                snap = by_id.get(source.snapshot_id)
                if not snap or not 1 <= source.start_line <= source.end_line <= source.start_line + 250:
                    raise access.AccessConflict("A source reference could not be verified.")
                rows = c.execute(text("""
                    SELECT start_line,content FROM afa.code_chunks WHERE analysis_id=:id AND file_path=:file
                    AND end_line>=:start AND start_line<=:end ORDER BY start_line
                """), {"id": snap.id, "file": source.file, "start": source.start_line, "end": source.end_line})
                lines = {}
                for first, content in rows:
                    for n, line in enumerate(content.split("\n"), first):
                        if source.start_line <= n <= source.end_line and lines.setdefault(n, line) != line:
                            raise access.AccessConflict("Indexed source lines disagree.")
                if len(lines) != source.end_line - source.start_line + 1:
                    raise access.AccessConflict("A source range is incomplete.")
                item = vector_store.ProjectMatch(snap, source.file, source.start_line, source.end_line,
                                                 "\n".join(lines[n] for n in sorted(lines)), None)
                checked[key] = chat_prompt.citation_for(item, 1, item.start, item.end)
            expected = checked[key]
            if expected is None or expected.model_copy(update={"evidence_id": source.evidence_id}) != source:
                raise access.AccessConflict("A saved citation no longer matches its pinned source.")


def impact_content(c, actor, project, data):
    report = impact_reports._load(c, actor, data.impact_id)
    if report.project_id != project:
        raise access.ResourceNotFound("Impact report not found.")
    sections = []
    for name in SECTIONS:
        bullets = []
        for item in report.result.sections[name]:
            label = item.kind.capitalize()
            refs = " ".join(f"[{n}]" for n in item.refs)
            priority = f" {item.priority} review priority. {item.reason}" if item.priority else ""
            bullets.append(f"{label} — {item.text}{priority} {refs}".strip())
        sections.append(Section(heading=name, bullets=bullets))
    sections.append(Section(heading="Verified source references", sources=report.result.sources,
                            paragraphs=[] if report.result.sources else ["No verified source references."]))
    return sections, pins(c, project, report.snapshot_ids), report.repository_ids, [
        "Saved impact report: " + report.title, "Coverage is partial. Multi-file dependencies may be missing."]


def conversation_content(c, actor, project, data):
    conv = chat_history.owned_conversation(c, actor, data.conversation_id, project_id=project)
    rows = c.execute(text("""
        SELECT * FROM afa.messages WHERE conversation_id=:id
          AND (CAST(:ids AS uuid[]) IS NULL OR id=ANY(CAST(:ids AS uuid[])))
        ORDER BY created_at,id LIMIT 61
    """), {"id": conv.id, "ids": data.message_ids}).mappings().all()
    if data.message_ids and set(data.message_ids) != {r["id"] for r in rows}:
        raise access.ResourceNotFound("A selected message is unavailable.")
    if not rows or len(rows) > 60:
        raise ChatInputError("Select between one and sixty saved messages for export.")
    sections, ids = [], set()
    for row in rows:
        msg = Message.model_validate(row)
        ids.update(msg.snapshot_ids)
        sections.append(Section(heading="Question" if msg.role == "user" else "Assistant response",
                                paragraphs=["Status: " + msg.status, msg.content], sources=msg.sources))
    return sections, pins(c, project, ids), conv.repository_ids, [
        "Saved conversation: " + conv.title, "Responses retain their original status and uncertainty. Citation numbers are local to each message."]


def functional_content(c, project, data, model):
    snapshots = chat_history.resolve_scope(c, project, model, data.repository_ids)
    if not snapshots or len(snapshots) > 20:
        raise ChatInputError("Choose between one and twenty connected, analyzed repositories.")
    sections = []
    for snap in snapshots:
        question = data.focus or {"overview": "What does this application do?", "rules": "validation HTTPException status default",
                                  "workflow": "Explain the functional workflow"}[data.kind]
        intent = chat_search.intent_for(question, 1)
        if data.kind == "overview" and not data.focus:
            intent = replace(intent, overview=True, paths=["readme.md"])
        if data.kind == "rules" and not data.focus:
            intent = replace(intent, patterns=[r"raise\s+HTTPException"])
        matches = chat_search.search(c, project, [snap], intent, 8, 0.47).matches
        section = Section(heading=snap.repository)
        if data.kind == "workflow":
            result = chat_grounding.Grounding().answer("Explain the workflow step by step: " + question, matches, 1)
            if result and result[1]:
                section.paragraphs.append(result[0])
                section.sources.extend(result[1])
        else:
            for item in matches:
                if data.kind == "rules":
                    for fact in chat_facts.extract(item):
                        if fact.kind == "error":
                            guards = fact.values.get("guards") or []
                            section_text = f"Explicit error in {fact.owner}: HTTP {fact.values['status']} — {fact.values['message']}."
                            if guards:
                                section_text += " Indexed guards: " + ", ".join(guards)
                            src = chat_prompt.citation_for(item, len(section.sources)+1, fact.start, fact.end)
                            if src and len(section.sources) < 6:
                                section.sources.append(src)
                                section.bullets.append(section_text + f" [{src.evidence_id}]")
                elif item.path.lower().endswith((".md", ".rst", ".txt")):
                    src = chat_prompt.citation_for(item, len(section.sources)+1, item.start, min(item.start+8, item.end))
                    if src and len(section.sources) < 2:
                        section.sources.append(src)
                        section.paragraphs.append(f"Repository documentation excerpt [{src.evidence_id}].")
        if not section.sources:
            section.paragraphs = [UNSUPPORTED]
        sections.append(section)
    if data.focus:
        sections.insert(0, Section(heading="Requested focus", paragraphs=[data.focus]))
    return sections, snapshots, data.repository_ids, ["Only bounded indexed excerpts were inspected. Unseen rules, helper behavior and dependencies remain unverified."]


def assemble(c, actor, project, data, model):
    if data.kind == "impact":
        parts = impact_content(c, actor, project.id, data)
    elif data.kind == "conversation":
        parts = conversation_content(c, actor, project.id, data)
    else:
        parts = functional_content(c, project.id, data, model)
    sections, snapshots, selected, limitations = parts
    content = Content(project=project.name, prepared_by=actor.name, sections=sections, limitations=limitations,
                      scope="Selected repositories" if selected else "All eligible at source creation",
                      snapshots=[ChatRepository(snapshot_id=s.id, repository_id=s.repository_id, repository=s.repository,
                          provider=s.provider, branch=s.branch, commit_sha=s.commit_sha) for s in snapshots])
    payload = content.model_dump_json()
    if len(payload.encode()) > 320_000 or sum(len(sec.sources) for sec in sections) > 100:
        raise ChatInputError("Choose fewer messages or a narrower source scope.")
    for value in [data.title, content.project, actor.name, *limitations, *(s.heading for s in sections),
                  *(v for s in sections for v in s.paragraphs + s.bullets), *(src.excerpt for s in sections for src in s.sources)]:
        check_text(value)
    verify_citations(c, snapshots, sections)
    return content, sorted(set(selected or []) | {s.repository_id for s in snapshots}), [s.id for s in snapshots]
