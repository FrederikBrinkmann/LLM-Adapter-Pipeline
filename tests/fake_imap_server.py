"""Kleiner IMAP-Server über TLS für Tests und E2E (nur lokal, nur das, was der Client braucht).

Nachrichten liegen als .eml-Dateien in einem Ordner; die UID ergibt sich aus der Reihenfolge der
Dateinamen (001-anfrage.eml, 002-...). Neue Dateien erscheinen beim nächsten Abruf. APPEND legt
Entwürfe in einem Unterordner Drafts ab. Das Zertifikat stammt von einer Test-CA, die erst beim
Start entsteht (cert-Ordner: ca.pem für SSL_CERT_FILE).

    python -m tests.fake_imap_server --port 9993 --mail-dir /tmp/mails --cert-dir /tmp/cert
"""
from __future__ import annotations

import argparse
import re
import socketserver
import ssl
import threading
from pathlib import Path

USER = "e2e@example.org"
PASSWORD = "e2e-imap-passwort"
UIDVALIDITY = 4711


def write_certificates(directory: Path, host: str = "localhost") -> tuple[Path, Path, Path]:
    """Test-CA und Serverzertifikat für host; liefert (ca.pem, server.pem, server.key)."""
    from .crypto_helpers import certificate, key_pem, make_ca, name, pem, rsa_key

    directory.mkdir(parents=True, exist_ok=True)
    ca, ca_key = make_ca("E2E Test CA")
    key = rsa_key()
    cert = certificate(name(host), key, ca.subject, ca_key, dns=host)
    paths = directory / "ca.pem", directory / "server.pem", directory / "server.key"
    paths[0].write_bytes(pem(ca))
    paths[1].write_bytes(pem(cert))
    paths[2].write_bytes(key_pem(key))
    return paths


class Mailstore:
    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.lock = threading.Lock()

    def messages(self) -> list[bytes]:
        files = sorted(p for p in self.directory.glob("*.eml") if p.is_file())
        return [p.read_bytes() for p in files]

    def append(self, folder: str, data: bytes) -> None:
        target = self.directory / folder
        target.mkdir(exist_ok=True)
        with self.lock:
            index = len(list(target.glob("*.eml"))) + 1
            (target / f"{index:03d}.eml").write_bytes(data)


class Handler(socketserver.StreamRequestHandler):
    store: Mailstore
    tls_versions: list[str]

    def send(self, line: str) -> None:
        self.wfile.write(line.encode() + b"\r\n")

    def handle(self) -> None:  # noqa: C901 - ein Befehl je Zweig
        version = getattr(self.connection, "version", lambda: None)()
        if version:
            self.tls_versions.append(version)
        self.send("* OK [CAPABILITY IMAP4rev1 AUTH=PLAIN] Test-IMAP bereit")
        logged_in = False
        while True:
            raw = self.rfile.readline(65536)
            if not raw:
                return
            line = raw.decode("utf-8", "replace").rstrip("\r\n")
            tag, _, rest = line.partition(" ")
            command, _, args = rest.partition(" ")
            command = command.upper()
            if command == "CAPABILITY":
                self.send("* CAPABILITY IMAP4rev1 UIDPLUS")
                self.send(f"{tag} OK CAPABILITY")
            elif command == "LOGIN":
                parts = re.findall(r'"((?:[^"\\]|\\.)*)"|(\S+)', args)
                values = [a or b for a, b in parts]
                if values[:2] == [USER, PASSWORD]:
                    logged_in = True
                    self.send(f"{tag} OK LOGIN")
                else:
                    self.send(f"{tag} NO [AUTHENTICATIONFAILED] Anmeldung fehlgeschlagen")
            elif command == "LOGOUT":
                self.send("* BYE")
                self.send(f"{tag} OK LOGOUT")
                return
            elif command == "NOOP":
                self.send(f"{tag} OK NOOP")
            elif not logged_in:
                self.send(f"{tag} NO nicht angemeldet")
            elif command == "LIST":
                for flags, folder in (("\\HasNoChildren", "INBOX"), ("\\HasNoChildren \\Drafts", "Drafts"),
                                      ("\\HasNoChildren \\Sent", "Sent")):
                    self.send(f'* LIST ({flags}) "/" {folder}')
                self.send(f"{tag} OK LIST")
            elif command in ("EXAMINE", "SELECT"):
                count = len(self.store.messages())
                self.send(f"* {count} EXISTS")
                self.send(f"* OK [UIDVALIDITY {UIDVALIDITY}] UIDs")
                self.send(f"* OK [UIDNEXT {count + 1}] Vorhersage")
                self.send(f"{tag} OK [READ-ONLY] {command}")
            elif command == "UID":
                self.uid(tag, args)
            elif command == "APPEND":
                match = re.search(r"(\S+) .*\{(\d+)\}$", args)
                if not match:
                    self.send(f"{tag} BAD APPEND")
                    continue
                self.send("+ bereit")
                data = self.rfile.read(int(match.group(2)))
                self.rfile.readline()
                self.store.append(match.group(1).strip('"'), data)
                self.send(f"{tag} OK APPEND")
            else:
                # Alles, was das Postfach verändern würde, kennt dieser Server gar nicht
                self.send(f"{tag} BAD {command} nicht unterstützt")

    def uid(self, tag: str, args: str) -> None:
        sub, _, rest = args.partition(" ")
        messages = self.store.messages()
        uids = list(range(1, len(messages) + 1))
        if sub.upper() == "SEARCH":
            match = re.match(r"(?:UID )?(\d+):\*", rest.strip())
            found = [u for u in uids if u >= int(match.group(1))] if match else uids
            self.send("* SEARCH" + "".join(f" {u}" for u in found))
            self.send(f"{tag} OK SEARCH")
            return
        if sub.upper() == "FETCH":
            ids, _, what = rest.partition(" ")
            wanted: list[int] = []
            for part in ids.split(","):
                if ":" in part:
                    start, end = part.split(":")
                    wanted += [u for u in uids if int(start) <= u <= (len(uids) if end == "*" else int(end))]
                elif part.isdigit() and int(part) in uids:
                    wanted.append(int(part))
            for uid in wanted:
                data = messages[uid - 1]
                if "RFC822.SIZE" in what.upper():
                    self.send(f"* {uid} FETCH (UID {uid} RFC822.SIZE {len(data)})")
                else:
                    self.wfile.write(f"* {uid} FETCH (UID {uid} BODY[] {{{len(data)}}}\r\n".encode() + data + b")\r\n")
            self.send(f"{tag} OK FETCH")
            return
        self.send(f"{tag} BAD UID {sub} nicht unterstützt")


class Server(socketserver.ThreadingMixIn, socketserver.TCPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, handler, context: ssl.SSLContext) -> None:
        self.context = context
        super().__init__(address, handler)

    def get_request(self):  # type: ignore[override]
        sock, address = super().get_request()
        return self.context.wrap_socket(sock, server_side=True), address


def serve(port: int, mail_dir: Path, cert_dir: Path, *, max_tls: ssl.TLSVersion | None = None,
          host: str = "127.0.0.1") -> tuple[Server, list[str]]:
    """Startet den Server im Hintergrund; liefert ihn und die Liste der ausgehandelten TLS-Versionen."""
    _, cert, key = write_certificates(cert_dir)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    if max_tls is not None:
        context.maximum_version = max_tls
    versions: list[str] = []
    handler = type("BoundHandler", (Handler,), {"store": Mailstore(mail_dir), "tls_versions": versions})
    server = Server((host, port), handler, context)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, versions


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=9993)
    parser.add_argument("--mail-dir", type=Path, required=True)
    parser.add_argument("--cert-dir", type=Path, required=True)
    args = parser.parse_args()
    args.mail_dir.mkdir(parents=True, exist_ok=True)
    server, _ = serve(args.port, args.mail_dir, args.cert_dir)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        server.shutdown()


if __name__ == "__main__":
    main()
