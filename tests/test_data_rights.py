"""Betroffenenrechte und Protokoll: Vorgang löschen, alle Daten eines Absenders löschen, Postfach mit Vorgängen
löschen, Lesen fremder Mandanten durch Betreiber protokollieren."""
from __future__ import annotations

from sqlmodel import select

from backend.app.db import AuditLog, Correction, Delivery, Job, Role, get_session

from .helpers import add_member, bearer, make_user, new_tenant


def _job(tenant_id: int, sender: str | None, **extra) -> int:
    from backend.app.db import UseCase

    with get_session() as session:
        uc = session.exec(select(UseCase).where(UseCase.tenant_id == tenant_id)).first()
        if uc is None:
            uc = UseCase(tenant_id=tenant_id, name="X", slug="x")
            session.add(uc)
            session.commit()
            session.refresh(uc)
        job = Job(tenant_id=tenant_id, use_case_id=uc.id, use_case_version=1, sender_email=sender,
                  input_text="Hallo", model_id="mock", **extra)
        session.add(job)
        session.commit()
        return job.id


def test_admin_deletes_a_single_job_with_everything_attached(client, seeded, admin_headers):
    job_id = _job(seeded.tenant_id, "kim@example.org")
    with get_session() as session:
        session.add(Correction(tenant_id=seeded.tenant_id, job_id=job_id, use_case_id=1, field="x", before="a", after="b"))
        session.commit()
    response = client.delete(f"/jobs/{job_id}", headers=admin_headers)
    assert response.status_code == 200 and response.json() == {"deleted": 1}
    with get_session() as session:
        assert session.get(Job, job_id) is None
        assert not session.exec(select(Correction).where(Correction.job_id == job_id)).all()
        assert not session.exec(select(Delivery).where(Delivery.job_id == job_id)).all()
        assert session.exec(select(AuditLog).where(AuditLog.action == "job.deleted",
                                                   AuditLog.target_id == job_id)).one()
    assert client.delete(f"/jobs/{job_id}", headers=admin_headers).status_code == 404


def test_reviewers_cannot_delete_and_other_tenants_are_untouched(client, seeded):
    other = new_tenant("rechte-fremd")
    foreign = _job(other.id, "kim@example.org")
    reviewer = make_user("pruefer@rechte.example")
    add_member(reviewer, seeded.tenant_id, Role.REVIEWER)
    own = _job(seeded.tenant_id, "kim@example.org")
    assert client.delete(f"/jobs/{own}", headers=bearer(reviewer, "demo")).status_code == 403
    admin = make_user("admin@rechte-fremd.example")
    add_member(admin, other.id, Role.ADMIN)
    assert client.delete(f"/jobs/{own}", headers=bearer(admin, "rechte-fremd")).status_code == 404
    with get_session() as session:
        assert session.get(Job, own) and session.get(Job, foreign)


def test_delete_everything_from_a_sender_or_domain(client, seeded, admin_headers):
    other = new_tenant("rechte-zwei")
    a = _job(seeded.tenant_id, "Kim@Example.org")
    b = _job(seeded.tenant_id, "kim@example.org")
    c = _job(seeded.tenant_id, "chef@example.org")
    keep = _job(seeded.tenant_id, "kim@example.org.evil.test")
    foreign = _job(other.id, "kim@example.org")
    url = "/jobs/delete-by-sender"
    assert client.post(url, headers=admin_headers, json={"sender": "kim@example.org"}).status_code == 422
    assert client.post(url, headers=admin_headers, json={"sender": "%", "confirm": True}).status_code == 422
    one = client.post(url, headers=admin_headers, json={"sender": "kim@example.org", "confirm": True})
    assert one.status_code == 200 and one.json() == {"deleted": 2}
    domain = client.post(url, headers=admin_headers, json={"sender": "@example.org", "confirm": True})
    assert domain.json() == {"deleted": 1}
    with get_session() as session:
        assert all(session.get(Job, j) is None for j in (a, b, c))
        assert session.get(Job, keep) and session.get(Job, foreign)
        entries = session.exec(select(AuditLog).where(AuditLog.action == "jobs.deleted_by_sender")
                               .order_by(AuditLog.id)).all()
    assert [e.details["deleted"] for e in entries[-2:]] == [2, 1]
    assert "kim@" not in str(entries[-1].details) and entries[-1].details["scope"] == "domain"


def test_mailbox_can_be_deleted_with_its_jobs(client, seeded, admin_headers):
    use_case = client.get("/usecases", headers=admin_headers).json()[0]["id"]
    body = {"name": "Weg", "protocol": "imap", "host": "posteo.de", "port": 993, "username": "ich@posteo.de",
            "password": "imap-passwort", "use_case_id": use_case, "access_mode": "read_only"}
    mailbox = client.post("/mailboxes", headers=admin_headers, json=body).json()["id"]
    job_id = _job(seeded.tenant_id, "kim@example.org", mailbox_id=mailbox, message_id="<weg@example.org>")
    assert client.delete(f"/mailboxes/{mailbox}?delete_jobs=true", headers=admin_headers).status_code == 204
    with get_session() as session:
        assert session.get(Job, job_id) is None
        entry = session.exec(select(AuditLog).where(AuditLog.action == "mailbox.deleted")
                             .order_by(AuditLog.id.desc())).first()
    assert entry.details["jobs_deleted"] == 1


def test_operator_reads_of_foreign_tenants_are_logged(client, seeded, superadmin_headers, admin_headers):
    job_id = _job(seeded.tenant_id, "kim@example.org")
    headers = {**superadmin_headers, "X-Tenant": "demo"}

    def staff_reads():
        with get_session() as session:
            return session.exec(select(AuditLog).where(AuditLog.action == "staff.read",
                                                       AuditLog.tenant_id == seeded.tenant_id)).all()

    before = len(staff_reads())
    assert client.get(f"/jobs/{job_id}", headers=headers).status_code == 200
    assert client.get("/jobs", headers=headers).status_code == 200
    assert client.get("/review", headers=headers).status_code == 200
    rows = staff_reads()[before:]
    assert [(r.target_type, r.details["view"]) for r in rows] == [("job", "detail"), ("jobs", "list"), ("jobs", "review")]
    # Mitglieder des Mandanten lesen ohne solchen Eintrag
    client.get(f"/jobs/{job_id}", headers=admin_headers)
    assert len(staff_reads()) == before + 3


def test_no_path_from_stored_customer_data_into_prompts_or_evaluation():
    """Kundenmails, Ergebnisse und Korrekturen fließen weder in Prompts anderer Vorgänge (keine Beispielsammlung,
    kein Few-Shot aus der Datenbank) noch in Auswertungsdaten: Prompt-Bau, Modellanbindung und evaluation/
    kennen die Datenbank nicht."""
    import ast
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    files = [*root.glob("backend/app/pipeline/*.py"), *root.glob("backend/app/llm/**/*.py"),
             *root.glob("backend/app/privacy/*.py"), *root.glob("evaluation/*.py")]
    assert len(files) > 10
    offenders = []
    for path in files:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.ImportFrom):
                names = [("." * node.level) + (node.module or "")]
            elif isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            for name in names:
                tail = name.lstrip(".")
                if tail in ("db", "sqlmodel", "sqlalchemy") or tail.startswith(("db.", "sqlmodel.", "sqlalchemy.")) \
                        or "backend.app.db" in tail or tail.endswith(".db"):
                    offenders.append(f"{path.relative_to(root)}: {name}")
    assert offenders == []
