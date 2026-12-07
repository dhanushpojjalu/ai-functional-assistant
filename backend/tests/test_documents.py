from datetime import datetime, timezone
from io import BytesIO
from os import environ
from uuid import uuid4
from zipfile import ZipFile

import pymupdf
import pytest
from docx import Document
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import text

from app.access_models import Role, Status
from app.config import Settings
from app.database import create_database_engine
from app.dependencies import current_user_id, get_engine
from app.document_models import Content, DocumentCreate, DocumentDetail, Section
from app.main import app
from app.services import access, document_render
from test_access_integration import TransactionEngine, seed_auth_user
from test_chat_integration import _repository, _snapshot


@pytest.mark.parametrize("extra", [{"format":"x"}, {"kind":"x"}, {"impact_id":uuid4()}, {"message_ids":[uuid4()]}])
def test_document_inputs(extra):
    with pytest.raises(ValidationError):
        DocumentCreate(**({"title":"Test title","kind":"overview"} | extra))


def test_word_pdf_preserve_text_and_wrap_without_writing_files(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    now = datetime.now(timezone.utc)
    note = "Insufficient evidence — résumé <img src='bad'>"
    line = "https://github.com/example/project/" + "long-segment-" * 60
    content = Content(project="Example", prepared_by="Reviewer", scope="All eligible",
                      snapshots=[], sections=[Section(heading="Assistant", paragraphs=[note, line, *["Repeat detail."]*100])],
                      limitations=["Incomplete coverage"])
    item = DocumentDetail(id=uuid4(), project_id=uuid4(), title="../Review", kind="conversation",
                          format="docx", status="ready", created_at=now, updated_at=now, impact_id=None,
                          conversation_id=uuid4(), repository_ids=[], snapshot_ids=[], content=content)
    word = document_render.render(item, "docx")
    assert ZipFile(BytesIO(word)).testzip() is None
    file = Document(BytesIO(word))
    assert file.core_properties.title == "../Review" and file.tables
    assert note in [p.text for p in file.paragraphs]
    assert line in [p.text for p in file.paragraphs]
    with pymupdf.open(stream=document_render.render(item, "pdf"), filetype="pdf") as pdf:
        assert len(pdf) > 1
        merged = "".join(p.get_text() for p in pdf)
        assert note in merged and "Human review required" in merged
        for page in pdf:
            for block in page.get_text("blocks"):
                assert 0 <= block[0] < block[2] <= page.rect.width
                assert 0 <= block[1] < block[3] <= page.rect.height
    assert not list(tmp_path.iterdir())


@pytest.mark.skipif(environ.get("RUN_PROJECT_DB_INTEGRATION") != "1", reason="Hosted PostgreSQL required.")
def test_document_api_permissions_persistence_and_download(monkeypatch):
    db = create_database_engine(Settings())
    try:
        with db.connect() as c:
            def actor(role,status):
                uid = seed_auth_user(c)
                access._update_profile(c,uid,role,status)
                return uid
            admin, pm, ba, viewer, pending, rejected = (
                actor(role,status) for role,status in [(Role.ADMIN,Status.APPROVED),(Role.PM,Status.APPROVED),
                    (Role.BA,Status.APPROVED),(Role.VIEWER,Status.APPROVED),(Role.BA,Status.PENDING),(Role.BA,Status.REJECTED)])
            project, other = uuid4(), uuid4()
            for p in (project,other):
                c.execute(text("INSERT INTO afa.projects(id,name,created_by) VALUES (:p,'Export fixture',:u)"),{"p":p,"u":admin})
            for uid, role in [(pm,'PM'),(ba,'BA'),(viewer,'VIEWER'),(pending,'BA'),(rejected,'BA')]:
                c.execute(text("INSERT INTO afa.project_members(project_id,user_id,role) VALUES (:p,:u,:r)"),
                          {"p":project,"u":uid,"r":role})
            conversation = uuid4()
            c.execute(text("INSERT INTO afa.conversations(id,project_id,user_id,title) VALUES (:id,:p,:u,'Saved chat')"),
                      {"id":conversation,"p":project,"u":pm})
            message = uuid4()
            c.execute(text("""
                INSERT INTO afa.messages(id,conversation_id,request_id,role,content,status)
                VALUES (:id,:c,:r,'assistant','Insufficient evidence in this source.','insufficient')
            """),{"id":message,"c":conversation,"r":uuid4()})
            who = [pm]
            monkeypatch.setitem(app.dependency_overrides,current_user_id,lambda: who[0])
            monkeypatch.setitem(app.dependency_overrides,get_engine,lambda: TransactionEngine(c))
            client = TestClient(app)
            root = f"/api/v1/projects/{project}/documents"
            data = {"title":"../../review","kind":"conversation","conversation_id":str(conversation),"message_ids":[str(message)]}
            for who[0] in (viewer,pending,rejected):
                assert client.post(root,json=data).status_code == 403
            for who[0] in (admin,ba):
                assert client.post(root,json=data).status_code == 404
            who[0] = pm
            assert client.post(f"/api/v1/projects/{other}/documents",json=data).status_code == 404
            assert client.post(root,json=dict(data,message_ids=[str(uuid4())])).status_code == 404
            assert client.post(root,json={"title":"Missing report","kind":"impact","impact_id":str(uuid4())}).status_code == 404
            created = client.post(root,json=data)
            assert created.status_code == 201
            item = created.json()
            path = "/api/v1/documents/"+item["id"]
            assert "Insufficient evidence" in created.text and "Status: insufficient" in created.text
            assert len(client.get(root).json()) == 1
            for fmt in ("docx","pdf"):
                out = client.get(path+"/download",params={"format":fmt})
                assert out.status_code == 200 and out.headers["content-type"] == document_render.MIME[fmt]
                assert out.headers["content-disposition"] == f'attachment; filename="afa-{item["id"]}.{fmt}"'
                assert out.headers["cache-control"] == "no-store"
            assert client.get(path+"/download?format=wrong").status_code == 422
            assert client.patch(path,json={"title":"New title"}).json()["title"] == "New title"
            for who[0] in (admin,ba):
                denied = [
                    client.get(path),
                    client.get(path + "/download", params={"format": "docx"}),
                    client.get(path + "/download", params={"format": "pdf"}),
                    client.patch(path, json={"title": "Not the owner"}),
                    client.delete(path),
                ]
                assert all(response.status_code == 404 for response in denied)
                assert all(set(response.json()) == {"detail"} for response in denied)
            who[0] = pm
            c.execute(text("DELETE FROM afa.project_members WHERE project_id=:p AND user_id=:u"),{"p":project,"u":pm})
            assert client.get(path).status_code == 404
            for fmt in ("docx", "pdf"):
                assert client.get(path + "/download", params={"format": fmt}).status_code == 404
            c.execute(text("INSERT INTO afa.project_members(project_id,user_id,role) VALUES (:p,:u,'PM')"),{"p":project,"u":pm})
            assert client.get(path).json()["title"] == "New title"
            assert client.delete(path).status_code == 204
            assert client.get(path).status_code == 404
            repository = _repository(c, project, "documents-fixture")
            original = _snapshot(c, repository, "a", "def example():\n    return 1")
            pinned = client.post(root,json={"title":"Pinned overview","kind":"overview","repository_ids":[str(repository)]})
            assert pinned.status_code == 201 and pinned.json()["snapshot_ids"] == [str(original)]
            pinned_path = "/api/v1/documents/" + pinned.json()["id"]
            _snapshot(c, repository, "b", "def example():\n    return 2")
            assert client.get(pinned_path).json()["snapshot_ids"] == [str(original)]
            c.execute(text("UPDATE afa.repositories SET disconnected_at=now() WHERE id=:id"),{"id":repository})
            assert client.get(pinned_path+"/download").status_code == 404
            assert client.get(root).json() == []
            c.rollback()
    finally:
        db.dispose()
