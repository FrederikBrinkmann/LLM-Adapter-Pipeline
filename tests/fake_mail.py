"""Nachgebaute IMAP-, POP3- und SMTP-Server für Tests.

Jeder Befehl wird zuerst protokolliert und dann durch dieselbe Sperre geprüft wie im echten
Client (channels/connect.py). So sehen Tests auch Versuche, die die Sperre abgefangen hätte.
"""
from __future__ import annotations

import imaplib
import poplib
import re
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import format_datetime

from backend.app.channels.connect import check_imap_command, check_pop3_command

MUTATING_IMAP = {"STORE", "EXPUNGE", "MOVE", "COPY", "DELETE", "RENAME", "CREATE", "SELECT", "CLOSE",
                 "UID STORE", "UID EXPUNGE", "UID MOVE", "UID COPY", "APPEND"}
_MONTHS = {m: i for i, m in enumerate(("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov",
                                       "Dec"), 1)}


def mail(n: int, *, sender: str = "kunde@example.org", days_ago: float = 0, message_id: str | None = None,
         attachment: bool = False, body: str | None = None) -> bytes:
    msg = EmailMessage()
    msg["From"] = f"Kunde {n} <{sender}>"
    msg["To"] = "postfach@example.org"
    msg["Subject"] = f"Anfrage {n}"
    msg["Date"] = format_datetime(datetime.now(timezone.utc) - timedelta(days=days_ago))
    if message_id != "":
        msg["Message-ID"] = message_id or f"<mail-{n}@example.org>"
    msg.set_content(body or f"Hallo, das ist Anfrage Nummer {n}. Bitte um Rückruf.")
    if attachment:
        msg.add_attachment(b"%PDF-1.4 geheim", maintype="application", subtype="pdf", filename="rechnung.pdf")
    return msg.as_bytes()


class FakeImap:
    def __init__(self, messages: dict[int, bytes] | None = None, *, uidvalidity: int = 7,
                 days_ago: dict[int, float] | None = None, folders: list[tuple[str, str]] | None = None,
                 login_error: str | None = None, uidnext: bool = True) -> None:
        self.messages = dict(messages or {})
        self.days_ago = dict(days_ago or {})
        self.uidvalidity = uidvalidity
        self.uidnext = uidnext
        self.folders = folders if folders is not None else [
            ("\\HasNoChildren", "INBOX"), ("\\HasNoChildren \\Drafts", "Drafts"), ("\\HasNoChildren \\Sent", "Sent"),
        ]
        self.login_error = login_error
        self.commands: list[tuple] = []
        self.appended: list[tuple[str, str, bytes]] = []
        self.allow_append = False
        self._responses: dict[str, list[bytes]] = {}

    # Verbindung
    def __call__(self, config):  # als connect-Fabrik verwendbar
        self.config = config
        return self

    def _cmd(self, name: str, *args) -> None:
        self.commands.append((name, *args))
        check_imap_command(name.split(" ")[0], tuple(name.split(" ")[1:]) + args, self.allow_append)

    def login(self, user, password):
        self._cmd("LOGIN", user)
        if self.login_error:
            raise imaplib.IMAP4.error(self.login_error)
        return "OK", [b"Logged in"]

    def logout(self):
        self.commands.append(("LOGOUT",))
        return "BYE", [b""]

    def list(self, directory='""', pattern="*"):
        self._cmd("LIST")
        lines = [f'({flags}) "/" "{name}"'.encode() for flags, name in self.folders]
        return "OK", lines

    def select(self, mailbox="INBOX", readonly=False):
        self._cmd("EXAMINE" if readonly else "SELECT", mailbox)
        if mailbox.strip('"') not in {name for _, name in self.folders}:
            return "NO", [b"Mailbox does not exist"]
        self._responses = {"UIDVALIDITY": [str(self.uidvalidity).encode()]}
        if self.uidnext:
            self._responses["UIDNEXT"] = [str(max(self.messages, default=0) + 1).encode()]
        return "OK", [str(len(self.messages)).encode()]

    def response(self, code):
        return code, self._responses.pop(code, [None])

    def _since(self, value: str) -> list[int]:
        day, month, year = value.split("-")
        cutoff = datetime(int(year), _MONTHS[month], int(day), tzinfo=timezone.utc)
        now = datetime.now(timezone.utc)
        return [u for u in self.messages if now - timedelta(days=self.days_ago.get(u, 0)) >= cutoff]

    def uid(self, command, *args):
        self._cmd(f"UID {command.upper()}", *args)
        command = command.upper()
        if command == "SEARCH":
            criteria = [a for a in args if a is not None]
            if criteria[0] == "SINCE":
                found = self._since(criteria[1])
            elif criteria[0] == "UID":
                start = int(criteria[1].split(":")[0])
                found = [u for u in self.messages if u >= start] or ([max(self.messages)] if self.messages else [])
            else:
                found = list(self.messages)
            return "OK", [" ".join(str(u) for u in sorted(found)).encode()]
        if command == "FETCH":
            uids = [int(x) for x in args[0].split(",")]
            if args[1] == "(UID RFC822.SIZE)":
                return "OK", [f"{i} (UID {u} RFC822.SIZE {len(self.messages[u])})".encode()
                              for i, u in enumerate(uids, 1) if u in self.messages]
            assert args[1] == "(BODY.PEEK[])", args
            uid = uids[0]
            if uid not in self.messages:
                return "OK", [None]
            raw = self.messages[uid]
            return "OK", [(f"1 (UID {uid} BODY[] {{{len(raw)}}}".encode(), raw), b")"]
        return "BAD", [b"unbekannt"]

    def append(self, mailbox, flags, date_time, message):
        self._cmd("APPEND", mailbox, flags)
        self.appended.append((mailbox, flags, message))
        return "OK", [b"APPEND completed"]

    # Diese Befehle darf der Code nie aufrufen; sie sind nur da, damit ein Aufruf auffällt
    def store(self, *args):
        self._cmd("STORE", *args)

    def expunge(self):
        self._cmd("EXPUNGE")

    def mutating_commands(self) -> list[tuple]:
        return [c for c in self.commands if c[0] in MUTATING_IMAP]


class FakePop3:
    def __init__(self, messages: list[tuple[str, bytes, float]] | None = None, *, login_error: bool = False,
                 top_supported: bool = True) -> None:
        self.messages = list(messages or [])  # (uidl, raw, days_ago)
        self.login_error = login_error
        self.top_supported = top_supported
        self.commands: list[str] = []

    def __call__(self, config):
        self.config = config
        return self

    def _cmd(self, line: str) -> None:
        self.commands.append(line)
        check_pop3_command(line)

    def user(self, name):
        self._cmd("USER")
        return b"+OK"

    def pass_(self, password):
        self._cmd("PASS")
        if self.login_error:
            raise poplib.error_proto(b"-ERR [AUTH] Authentication failed for " + password.encode())
        return b"+OK"

    def stat(self):
        self._cmd("STAT")
        return len(self.messages), sum(len(m[1]) for m in self.messages)

    def uidl(self, which=None):
        self._cmd("UIDL")
        return b"+OK", [f"{i} {uidl}".encode() for i, (uidl, _, _) in enumerate(self.messages, 1)], 0

    def list(self, which=None):
        self._cmd("LIST")
        return b"+OK", [f"{i} {len(raw)}".encode() for i, (_, raw, _) in enumerate(self.messages, 1)], 0

    def top(self, which, howmuch):
        self._cmd(f"TOP {which} {howmuch}")
        if not self.top_supported:
            raise poplib.error_proto(b"-ERR TOP not supported")
        _, raw, days = self.messages[which - 1]
        head = raw.split(b"\n\n", 1)[0]
        date = format_datetime(datetime.now(timezone.utc) - timedelta(days=days)).encode()
        head = re.sub(rb"(?m)^Date: .*$", b"Date: " + date, head)
        return b"+OK", head.splitlines(), len(head)

    def retr(self, which):
        self._cmd(f"RETR {which}")
        raw = self.messages[which - 1][1]
        return b"+OK", raw.splitlines(), len(raw)

    def dele(self, which):
        self._cmd(f"DELE {which}")

    def quit(self):
        self.commands.append("QUIT")
        return b"+OK"


class FakeSmtp:
    def __init__(self, *, login_error: bool = False) -> None:
        self.login_error = login_error
        self.sent: list[tuple[EmailMessage, str, list[str]]] = []
        self.commands: list[str] = []

    def __call__(self, config):
        self.config = config
        return self

    def login(self, user, password):
        self.commands.append("AUTH")
        if self.login_error:
            import smtplib

            raise smtplib.SMTPAuthenticationError(535, b"5.7.8 Authentication failed: " + password.encode())

    def send_message(self, message, from_addr=None, to_addrs=None):
        self.commands.append("SEND")
        self.sent.append((message, from_addr, list(to_addrs or [])))
        return {}

    def quit(self):
        self.commands.append("QUIT")
