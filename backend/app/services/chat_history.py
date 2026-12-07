from json import dumps
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.access_models import Permission
from app.chat_models import ChatAnswer, Conversation, Message
from app.services import access, projects
from app.services.vector_store import project_snapshots


class ChatInputError(ValueError):
    pass


def resolve_scope(connection, project_id, model, repository_ids):
    snapshots = project_snapshots(connection, project_id, model=model, repository_ids=repository_ids)
    if repository_ids is not None and set(repository_ids) != {item.repository_id for item in snapshots}:
        raise ChatInputError("Select only connected, analyzed repositories in this project.")
    return snapshots


def list_conversations(connection, profile, project_id, limit, offset):
    access.require_project_access(connection, profile, project_id, Permission.AI_ASK)
    rows = connection.execute(text("""
        SELECT * FROM afa.conversations WHERE project_id=:project AND user_id=:owner
        ORDER BY updated_at DESC, id DESC LIMIT :limit OFFSET :offset
    """), {"project": project_id, "owner": profile.id, "limit": limit, "offset": offset}).mappings()
    return [Conversation.model_validate(row) for row in rows]


def owned_conversation(connection, profile, conversation_id, *, project_id=None):
    access.require_permission(profile, Permission.AI_ASK)
    row = connection.execute(text("""
        SELECT * FROM afa.conversations WHERE id=:id AND user_id=:owner
          AND (CAST(:project AS uuid) IS NULL OR project_id=:project)
    """), {"id": conversation_id, "owner": profile.id, "project": project_id}).mappings().one_or_none()
    if row is None:
        raise access.ResourceNotFound("Conversation not found.")
    access.require_project_access(connection, profile, row["project_id"], Permission.AI_ASK)
    return Conversation.model_validate(row)


def create_conversation(connection, profile, project_id, title, repository_ids):
    row = connection.execute(text("""
        INSERT INTO afa.conversations (id, project_id, user_id, title, repository_ids)
        VALUES (:id, :project, :owner, :title, :repositories) RETURNING *
    """), {"id": uuid4(), "project": project_id, "owner": profile.id,
           "title": title, "repositories": repository_ids}).mappings().one()
    return Conversation.model_validate(row)


def change_conversation(connection, profile, conversation_id, title=None):
    conversation = owned_conversation(connection, profile, conversation_id)
    actor = projects.lock_project(connection, profile, conversation.project_id, Permission.AI_ASK)
    owned_conversation(connection, actor, conversation_id)
    params = {"id": conversation_id, "title": title, "owner": actor.id}
    if title is None:
        connection.execute(text("DELETE FROM afa.conversations WHERE id=:id AND user_id=:owner"), params)
        return None
    row = connection.execute(text("""
        UPDATE afa.conversations SET title=:title, updated_at=clock_timestamp()
        WHERE id=:id AND user_id=:owner RETURNING *
    """), params).mappings().one()
    return Conversation.model_validate(row)


def recent_questions(connection, conversation_id):
    if conversation_id is None:
        return []
    rows = connection.execute(text("""
        SELECT content FROM afa.messages WHERE conversation_id=:id AND role='user'
        ORDER BY created_at DESC, id DESC LIMIT 2
    """), {"id": conversation_id}).scalars().all()
    return list(reversed(rows))


def _visible(row, permitted_ids):
    data = dict(row)
    if set(row["snapshot_ids"]) - permitted_ids:
        data.update(content="This answer is unavailable because its sources are no longer accessible.",
                    status="unavailable", sources=[], snapshot_ids=[], timings={})
    return Message.model_validate(data)


def _visible_ids(connection, project_id, rows):
    snapshot_ids = {snapshot_id for row in rows for snapshot_id in row["snapshot_ids"]}
    return {item.id for item in project_snapshots(connection, project_id, snapshot_ids=list(snapshot_ids))} if snapshot_ids else set()


def list_messages(connection, profile, conversation_id, limit, offset):
    conversation = owned_conversation(connection, profile, conversation_id)
    rows = connection.execute(text("""
        SELECT * FROM afa.messages WHERE conversation_id=:id
        ORDER BY created_at DESC, id DESC LIMIT :limit OFFSET :offset
    """), {"id": conversation.id, "limit": limit, "offset": offset}).mappings().all()
    visible = _visible_ids(connection, conversation.project_id, rows)
    return [_visible(row, visible) for row in reversed(rows)]


def _answer(conversation_id, message):
    return ChatAnswer(conversation_id=conversation_id, message_id=message.id, answer=message.content,
                      status=message.status, sources=message.sources, snapshot_ids=message.snapshot_ids,
                      timings=message.timings)


def prior_answer(connection, profile, project_id, question):
    row = connection.execute(text("""
        SELECT m.*, q.content AS original_question FROM afa.messages m
        JOIN afa.conversations c ON c.id=m.conversation_id
        JOIN afa.messages q ON q.conversation_id=c.id AND q.request_id=m.request_id AND q.role='user'
        WHERE c.user_id=:owner AND c.project_id=:project AND m.request_id=:request AND m.role='assistant'
    """), {"owner": profile.id, "project": project_id, "request": question.request_id}).mappings().one_or_none()
    if row is None:
        return None
    if (row["original_question"] != question.question
            or (question.conversation_id and question.conversation_id != row["conversation_id"])):
        raise access.AccessConflict("This request identifier already belongs to another question.")
    return _answer(row["conversation_id"], _visible(row, _visible_ids(connection, project_id, [row])))


def persist_turn(connection, profile, project_id, question, repositories, inspected, used, result):
    actor = projects.lock_project(connection, profile, project_id, Permission.AI_ASK)
    connection.execute(text("SELECT id FROM afa.profiles WHERE id=:owner FOR SHARE"), {"owner": actor.id})
    access.require_project_access(connection, access.verified_profile(connection, actor.id), project_id, Permission.AI_ASK)
    existing = prior_answer(connection, actor, project_id, question)
    if existing:
        return existing
    if inspected:
        visible = {item.id for item in project_snapshots(connection, project_id, snapshot_ids=inspected)}
        if visible != set(inspected):
            raise access.AccessConflict("Source access changed during this request. Try again.")
    if question.conversation_id:
        conversation = owned_conversation(connection, actor, question.conversation_id, project_id=project_id)
    else:
        title = " ".join(question.question.split())[:100].strip() or "New conversation"
        conversation = create_conversation(connection, actor, project_id, title, repositories)
    answer, sources, status, timings = result
    params = {"id": conversation.id, "request": question.request_id, "question": question.question,
              "assistant": uuid4(), "user": uuid4(), "answer": answer, "status": status,
              "sources": dumps([source.model_dump(mode="json") for source in sources]),
              "snapshots": used, "timings": dumps(timings)}
    try:
        rows = connection.execute(text("""
            INSERT INTO afa.messages (id, conversation_id, request_id, role, content, status, sources, snapshot_ids, timings)
            VALUES (:user, :id, :request, 'user', :question, 'question', '[]', '{}', '{}'),
                   (:assistant, :id, :request, 'assistant', :answer, :status,
                    CAST(:sources AS jsonb), CAST(:snapshots AS uuid[]), CAST(:timings AS jsonb))
            RETURNING *
        """), params).mappings().all()
    except IntegrityError as error:
        if getattr(getattr(error.orig, "diag", None), "constraint_name", None) == "messages_request_id_role_key":
            raise access.AccessConflict("This request identifier already belongs to another question.") from None
        raise
    connection.execute(text("""
        UPDATE afa.conversations SET repository_ids=:repositories, updated_at=clock_timestamp() WHERE id=:id
    """), {"id": conversation.id, "repositories": repositories})
    message = next(row for row in rows if row["role"] == "assistant")
    return _answer(conversation.id, Message.model_validate(message))
