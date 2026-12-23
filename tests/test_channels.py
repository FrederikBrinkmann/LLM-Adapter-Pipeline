"""Kanäle: IMAP und POP3 lesen nur, SMTP sendet genau an die angegebenen Empfänger."""
from __future__ import annotations

import ssl
from email.message import EmailMessage

import pytest

from backend.app import net_guard
from backend.app.channels import (
    IMAP_FAILED,
    POP3_FAILED,
    SMTP_FAILED,
    ChannelError,
    FetchLimits,
    ImapSource,
    ImapStore,
    Pop3Source,
    ReadOnlyViolation,
    ServerConfig,
    SmtpSender,
    source_for,
)
from backend.app.channels import connect
from backend.app.channels.imap import decode_folder, encode_folder, find_folder, parse_list, quote

from .fake_mail import FakeImap, FakePop3, FakeSmtp, mail

SECRET = "sehr-geheimes-passwort"
CONFIG = ServerConfig("imap.example.org", 993, "ssl", "postfach@example.org", SECRET)


def run(source, cursor=None, limits=FetchLimits()):
    items = list(source.fetch(cursor, limits))
    return [i for i in items if i.raw], items[-1].cursor if items else cursor


# IMAP --------------------------------------------------------------------------------------
def test_imap_first_sync_reads_only_the_date_window_and_changes_nothing():
    fake = FakeImap({1: mail(1), 2: mail(2), 3: mail(3)}, days_ago={1: 30, 2: 2, 3: 0.1})
    got, cursor = run(ImapSource(CONFIG, "INBOX", connect=fake))
    assert [i.ref for i in got] == ["2", "3"]
    assert cursor == {"uidvalidity": 7, "last_uid": 3}
    assert fake.mutating_commands() == []
    assert ("EXAMINE", '"INBOX"') in fake.commands
    fetches = [c for c in fake.commands if c[0] == "UID FETCH"]
    assert all(c[2] in ("(BODY.PEEK[])", "(UID RFC822.SIZE)") for c in fetches)
    assert fake.commands[-1] == ("LOGOUT",)


def test_imap_resumes_after_cursor_and_handles_uidvalidity_change():
    fake = FakeImap({1: mail(1), 2: mail(2)})
    _, cursor = run(ImapSource(CONFIG, connect=fake))
    fake.messages[3] = mail(3)
    got, cursor = run(ImapSource(CONFIG, connect=fake), cursor)
    assert [i.ref for i in got] == ["3"] and cursor["last_uid"] == 3
    got, cursor = run(ImapSource(CONFIG, connect=fake), cursor)
    assert got == [] and cursor["last_uid"] == 3  # UID 3:* liefert 3 wieder, wird aber nicht erneut gelesen
    # Server hat die UIDs neu vergeben: Abgleich über das Zeitfenster (Duplikate fängt die Message-ID ab)
    fake.uidvalidity = 99
    fake.messages = {10: mail(1), 11: mail(2), 12: mail(3)}
    got, cursor = run(ImapSource(CONFIG, connect=fake), cursor)
    assert [i.ref for i in got] == ["10", "11", "12"] and cursor == {"uidvalidity": 99, "last_uid": 12}
    assert fake.mutating_commands() == []


def test_imap_limits_count_and_size():
    big = mail(9, body="x" * 5000)
    fake = FakeImap({1: mail(1), 2: big, 3: mail(3), 4: mail(4)})
    items = list(ImapSource(CONFIG, connect=fake).fetch(None, FetchLimits(max_messages=3, max_bytes=3000)))
    assert [(i.ref, i.skipped, bool(i.raw)) for i in items] == [("1", None, True), ("2", "too_large", False),
                                                                 ("3", None, True)]
    assert items[-1].cursor["last_uid"] == 3  # nicht bis UIDNEXT: UID 4 kommt beim nächsten Abruf
    assert not any(c[0] == "UID FETCH" and c[1] == "2" and c[2] == "(BODY.PEEK[])" for c in fake.commands)
    got, _ = run(ImapSource(CONFIG, connect=fake), items[-1].cursor)
    assert [i.ref for i in got] == ["4"]


def test_imap_empty_window_moves_cursor_to_uidnext():
    fake = FakeImap({1: mail(1), 2: mail(2)}, days_ago={1: 40, 2: 30})
    got, cursor = run(ImapSource(CONFIG, connect=fake))
    assert got == [] and cursor["last_uid"] == 2
    fake.uidnext = False  # ohne UIDNEXT: höchste vorhandene UID
    got, cursor = run(ImapSource(CONFIG, connect=fake))
    assert got == [] and cursor["last_uid"] == 2


def test_imap_errors_are_sanitized():
    fake = FakeImap(login_error=f"[AUTHENTICATIONFAILED] wrong password {SECRET}")
    with pytest.raises(ChannelError) as info:
        list(ImapSource(CONFIG, connect=fake).fetch(None, FetchLimits()))
    assert info.value.message == IMAP_FAILED and SECRET not in str(info.value)
    with pytest.raises(ChannelError) as info:
        ImapSource(CONFIG, connect=fake).check()
    assert info.value.message == IMAP_FAILED
    missing = FakeImap({1: mail(1)})
    with pytest.raises(ChannelError, match="Ordner 'Archiv' nicht gefunden"):
        list(ImapSource(CONFIG, "Archiv", connect=missing).fetch(None, FetchLimits()))


def test_imap_check_lists_folders_without_changes():
    fake = FakeImap({1: mail(1)})
    result = ImapSource(CONFIG, connect=fake).check()
    assert result == {"ok": True, "tls": None, "messages": 1, "folders": ["INBOX", "Drafts", "Sent"],
                      "drafts_folder": "Drafts", "sent_folder": "Sent"}
    assert fake.mutating_commands() == []


def test_server_config_never_plaintext_and_hides_password():
    with pytest.raises(ChannelError):
        ServerConfig("imap.example.org", 143, "none", "u", "p")
    assert SECRET not in repr(CONFIG)


# Sperre im echten Client ---------------------------------------------------------------------
@pytest.mark.parametrize("name,args", [
    ("STORE", ("1", "+FLAGS", "(\\Seen)")), ("EXPUNGE", ()), ("SELECT", ('"INBOX"',)), ("MOVE", ("1", "Trash")),
    ("COPY", ("1", "Trash")), ("DELETE", ("INBOX",)), ("CREATE", ("Neu",)), ("CLOSE", ()),
    ("UID", ("STORE", "1", "+FLAGS", "(\\Deleted)")), ("UID", ("MOVE", "1", "Trash")), ("UID", ("EXPUNGE", "1")),
    ("APPEND", ('"Drafts"', None, None)),
])
def test_guarded_imap_client_refuses_mutating_commands_before_sending(name, args):
    client = object.__new__(connect.GuardedIMAP4_SSL)
    sent = []
    client._new_tag = lambda: sent.append(name) or b"A1"  # würde als Erstes beim Senden gebraucht
    with pytest.raises(ReadOnlyViolation):
        client._command(name, *args)
    assert sent == []


def test_guarded_clients_allow_reading_and_explicit_append():
    connect.check_imap_command("EXAMINE", ('"INBOX"',), False)
    connect.check_imap_command("UID", ("FETCH", "1", "(BODY.PEEK[])"), False)
    connect.check_imap_command("UID", ("SEARCH", None, "SINCE", "01-Jan-2026"), False)
    connect.check_imap_command("APPEND", ('"Drafts"',), True)
    connect.check_pop3_command(b"RETR 1")
    with pytest.raises(ReadOnlyViolation):
        connect.check_pop3_command(b"DELE 1")
    pop = object.__new__(connect.GuardedPOP3)
    with pytest.raises(ReadOnlyViolation):
        pop._putcmd("DELE 1")


def test_mail_connections_go_to_the_checked_address(monkeypatch):
    """POP3 und SMTP wie IMAP: einmal auflösen, geprüfte Adresse verbinden, sonst nichts."""
    monkeypatch.setattr(net_guard.settings, "allow_private_targets", False)
    monkeypatch.setattr(net_guard, "_resolve", lambda host, port: ["93.184.216.34"])
    connected = []

    def connect_to(address, timeout=None, *args):
        connected.append(address)
        raise OSError("kein Netz im Test")

    monkeypatch.setattr(net_guard.socket, "create_connection", connect_to)
    for opener, port, tls in [(connect.open_pop3, 995, "ssl"), (connect.open_pop3, 110, "starttls"),
                              (connect.open_smtp, 465, "ssl"), (connect.open_smtp, 587, "starttls"),
                              (connect.open_imap, 143, "starttls")]:
        with pytest.raises(OSError):
            opener(ServerConfig("mail.example.org", port, tls, "u", "p", timeout=1))
    assert connected == [("93.184.216.34", p) for p in (995, 110, 465, 587, 143)]
    monkeypatch.setattr(net_guard, "_resolve", lambda host, port: ["10.0.0.5"])
    with pytest.raises(net_guard.BlockedTarget):
        connect.open_smtp(ServerConfig("mail.example.org", 465, "ssl", "u", "p", timeout=1))
    assert len(connected) == 5


def test_tls_context_verifies_certificates():
    context = connect.tls_context()
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
    assert context.minimum_version >= ssl.TLSVersion.TLSv1_2


# Ordner ------------------------------------------------------------------------------------
def test_folder_names_and_special_use():
    assert encode_folder("Entwürfe") == "Entw&APw-rfe" and decode_folder("Entw&APw-rfe") == "Entwürfe"
    assert encode_folder("A&B") == "A&-B" and decode_folder("A&-B") == "A&B"
    assert quote('Sent "x"') == '"Sent \\"x\\""'
    folders = parse_list([b'(\\HasNoChildren) "." "INBOX"', b'(\\HasNoChildren) "." "Entw&APw-rfe"',
                          b'(\\HasNoChildren \\Sent) "." "Gesendete Objekte"', b'(\\Noselect) "." "Drafts"'])
    assert find_folder(folders, "drafts") == "Entwürfe"  # Rückfallname, Drafts ist nicht wählbar
    assert find_folder(folders, "sent") == "Gesendete Objekte"  # SPECIAL-USE
    assert find_folder(folders, "drafts", "entwürfe") == "Entwürfe"
    assert find_folder([("INBOX", set())], "drafts") is None


def test_imap_store_appends_draft_with_flags_and_never_touches_other_mail():
    fake = FakeImap({1: mail(1)})
    message = EmailMessage()
    message["Subject"] = "Re: Anfrage"
    message.set_content("Entwurf")
    assert ImapStore(CONFIG, connect=fake).append(message, "drafts") == "Drafts"
    assert fake.appended[0][0] == '"Drafts"' and fake.appended[0][1] == "(\\Draft \\Seen)"
    assert b"Re: Anfrage" in fake.appended[0][2]
    assert fake.allow_append is False  # nur für diesen einen Befehl freigegeben
    assert [c[0] for c in fake.mutating_commands()] == ["APPEND"]
    no_drafts = FakeImap(folders=[("\\HasNoChildren", "INBOX")])
    with pytest.raises(ChannelError, match="Kein Ordner für Entwürfe"):
        ImapStore(CONFIG, connect=no_drafts).append(message, "drafts")
    assert no_drafts.appended == []


# POP3 --------------------------------------------------------------------------------------
def test_pop3_reads_window_tracks_uidl_and_never_deletes():
    fake = FakePop3([("a", mail(1), 30), ("b", mail(2), 3), ("c", mail(3), 1)])
    pop_config = ServerConfig("pop.example.org", 995, "ssl", "u", SECRET)
    got, cursor = run(Pop3Source(pop_config, connect=fake))
    assert [i.ref for i in got] == ["2", "3"] and len(cursor["seen"]) == 3
    assert not any(c.startswith("DELE") for c in fake.commands) and fake.commands[-1] == "QUIT"
    # Neue Nachricht, eine alte vom Server gelöscht (vom Mailprogramm): Cursor hält nur vorhandene
    fake.messages = fake.messages[1:] + [("d", mail(4), 0)]
    got, cursor = run(Pop3Source(pop_config, connect=fake), cursor)
    assert [i.ref for i in got] == ["3"] and b"Anfrage 4" in got[0].raw
    assert len(cursor["seen"]) == 3
    got, _ = run(Pop3Source(pop_config, connect=fake), cursor)
    assert got == []
    assert not any(c.startswith("DELE") for c in fake.commands)


def test_pop3_without_top_imports_nothing_old_and_errors_are_sanitized():
    fake = FakePop3([("a", mail(1), 0), ("b", mail(2), 0)], top_supported=False)
    got, cursor = run(Pop3Source(ServerConfig("pop.example.org", 995, "ssl", "u", "p"), connect=fake))
    assert got == [] and len(cursor["seen"]) == 2
    bad = FakePop3(login_error=True)
    with pytest.raises(ChannelError) as info:
        list(Pop3Source(ServerConfig("pop.example.org", 995, "ssl", "u", SECRET), connect=bad).fetch(None, FetchLimits()))
    assert info.value.message == POP3_FAILED and SECRET not in str(info.value)
    assert bad.commands[-1] == "QUIT"


# SMTP --------------------------------------------------------------------------------------
def test_smtp_sends_only_to_given_recipients_and_sanitizes_errors():
    fake = FakeSmtp()
    sender = SmtpSender(ServerConfig("smtp.example.org", 465, "ssl", "u", SECRET), "postfach@example.org",
                        connect=fake)
    message = EmailMessage()
    message["To"] = "kunde@example.org"
    message["Bcc"] = "heimlich@example.net"
    message.set_content("Hallo")
    sender.send(message, ["kunde@example.org"])
    assert fake.sent[0][1:] == ("postfach@example.org", ["kunde@example.org"])
    assert fake.commands == ["AUTH", "SEND", "QUIT"]
    with pytest.raises(ChannelError) as info:
        SmtpSender(ServerConfig("smtp.example.org", 465, "ssl", "u", SECRET), "a@example.org",
                   connect=FakeSmtp(login_error=True)).send(message, ["kunde@example.org"])
    assert info.value.message == SMTP_FAILED and SECRET not in str(info.value)


def test_registry_knows_mail_types():
    assert isinstance(source_for("imap", CONFIG), ImapSource)
    with pytest.raises(ChannelError):
        source_for("matrix", CONFIG)

