from __future__ import annotations

from email.message import EmailMessage

from sqlmodel import select

from backend.app.db import Mailbox, UseCase, get_session
from backend.app.security import encrypt_secret
from backend.app.services.mail import ingest_parsed, parse_message


def _raw(message_id: str = "<abc@example.org>") -> bytes:
    msg = EmailMessage()
    msg["From"] = "=?utf-8?q?J=C3=BCrgen_M=C3=BCller?= <juergen@example.org>"
    msg["Subject"] = "=?utf-8?q?R=C3=BCckfrage_Rechnung?="
    msg["Message-ID"] = message_id
    msg["In-Reply-To"] = "<frueher@example.org>"
    msg.set_content("Bitte schicken Sie mir die Rechnung zu B-2026-46102.")
    msg.add_alternative("<p>Bitte schicken <b>Sie</b> mir die Rechnung.</p>", subtype="html")
    return msg.as_bytes()


def test_parse_message_decodes_headers_and_prefers_plain_text():
    mail = parse_message(_raw())
    assert mail.sender_name == "Jürgen Müller"
    assert mail.sender_email == "juergen@example.org"
    assert mail.subject == "Rückfrage Rechnung"
    assert mail.message_id == "<abc@example.org>"
    assert mail.in_reply_to == "<frueher@example.org>"
    assert mail.text.startswith("Bitte schicken Sie mir die Rechnung zu B-2026-46102")


def test_html_only_mail_is_stripped():
    msg = EmailMessage()
    msg["From"] = "a@example.org"
    msg.set_content("<div>Hallo<br>Welt</div><script>x()</script>", subtype="html")
    assert parse_message(msg.as_bytes()).text == "Hallo\nWelt"


def test_duplicate_message_id_creates_one_job(seeded):
    with get_session() as session:
        use_case = session.exec(select(UseCase).where(UseCase.slug == "kundenservice")).first()
        mailbox = Mailbox(tenant_id=seeded.tenant_id, name="Support", imap_host="imap.example.org",
                          username="support", password_encrypted=encrypt_secret("pw"), use_case_id=use_case.id)
        session.add(mailbox)
        session.commit()
        session.refresh(mailbox)
        first = ingest_parsed(session, mailbox, parse_message(_raw()))
        second = ingest_parsed(session, mailbox, parse_message(_raw()))
        third = ingest_parsed(session, mailbox, parse_message(_raw("<other@example.org>")))
    assert first and third and second is None
