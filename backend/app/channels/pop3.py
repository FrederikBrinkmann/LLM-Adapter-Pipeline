"""POP3: neue Nachrichten lesen. Nur UIDL, LIST, TOP, RETR und QUIT; DELE wird nie gesendet."""
from __future__ import annotations

import email
import hashlib
import logging
import poplib
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any

from .base import ChannelError, Cursor, FetchLimits, InboundItem, ServerConfig
from .connect import open_pop3, tls_info

logger = logging.getLogger(__name__)

POP3_FAILED = "Verbindung oder Anmeldung am POP3-Server fehlgeschlagen"
POP3_ERRORS = (poplib.error_proto, OSError, ValueError, EOFError)


def uidl_key(uidl: str) -> str:
    """Gespeichert wird nur ein kurzer Hash der UIDL (hält den Cursor klein)."""
    return hashlib.sha256(uidl.encode("utf-8", "replace")).hexdigest()[:16]


def _pairs(lines: list[bytes]) -> dict[int, str]:
    out = {}
    for line in lines or []:
        parts = line.decode("utf-8", "replace").split()
        if len(parts) >= 2 and parts[0].isdigit():
            out[int(parts[0])] = parts[1]
    return out


def _header_date(lines: list[bytes]) -> datetime | None:
    try:
        value = email.message_from_bytes(b"\r\n".join(lines)).get("Date")
        parsed = parsedate_to_datetime(value) if value else None
    except (TypeError, ValueError, IndexError):
        return None
    if parsed is not None and parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


class Pop3Source:
    """Cursor: {"seen": [Hash der UIDL, ...]} – nur UIDL, die noch auf dem Server liegen.

    Erster Abruf: von der neuesten Nachricht rückwärts per TOP (nur Kopfzeilen) bis zur ersten,
    die älter als initial_days ist; alles davor gilt als gesehen.
    """

    kind = "pop3"

    def __init__(self, config: ServerConfig, connect: Callable[[ServerConfig], Any] | None = None) -> None:
        self.config = config
        self._connect = connect or open_pop3
        self.last_tls: dict[str, str] | None = None

    def _open(self) -> Any:
        pop = self._connect(self.config)
        self.last_tls = tls_info(pop)
        try:
            pop.user(self.config.username)
            pop.pass_(self.config.password)
        except poplib.error_proto as exc:
            _quit(pop)
            raise ChannelError(POP3_FAILED, kind="auth") from exc
        except BaseException:
            _quit(pop)
            raise
        return pop

    def fetch(self, cursor: Cursor | None, limits: FetchLimits) -> Iterator[InboundItem]:
        try:
            pop = self._open()
        except POP3_ERRORS as exc:
            raise ChannelError(POP3_FAILED) from exc
        try:
            yield from self._fetch(pop, cursor, limits)
        except ChannelError:
            raise
        except POP3_ERRORS as exc:
            raise ChannelError(POP3_FAILED) from exc
        finally:
            _quit(pop)

    def _fetch(self, pop: Any, cursor: Cursor | None, limits: FetchLimits) -> Iterator[InboundItem]:
        uidls = _pairs(pop.uidl()[1])
        sizes = {num: int(size) for num, size in _pairs(pop.list()[1]).items() if size.isdigit()}
        keys = {num: uidl_key(uidl) for num, uidl in uidls.items()}
        numbers = sorted(keys)
        if cursor and isinstance(cursor.get("seen"), list):
            seen = set(cursor["seen"]) & set(keys.values())
        else:
            seen = self._older_than_window(pop, numbers, keys, limits)
        candidates = [num for num in numbers if keys[num] not in seen]
        batch = candidates[: max(limits.max_messages, 0)]
        for num in batch:
            seen.add(keys[num])
            step = {"seen": sorted(seen)}
            if sizes.get(num, 0) > limits.max_bytes:
                yield InboundItem(cursor=step, ref=str(num), skipped="too_large")
                continue
            _, lines, _ = pop.retr(num)
            raw = b"\r\n".join(lines) + b"\r\n"
            if len(raw) > limits.max_bytes:
                yield InboundItem(cursor=step, ref=str(num), skipped="too_large")
            else:
                yield InboundItem(cursor=step, raw=raw, ref=str(num))
        yield InboundItem(cursor={"seen": sorted(seen)})

    def _older_than_window(self, pop: Any, numbers: list[int], keys: dict[int, str], limits: FetchLimits) -> set[str]:
        cutoff = datetime.now(timezone.utc) - timedelta(days=max(limits.initial_days, 0))
        for index in range(len(numbers) - 1, -1, -1):
            try:
                date = _header_date(pop.top(numbers[index], 0)[1])
            except poplib.error_proto:
                date = cutoff - timedelta(days=1)  # ohne TOP: vorsichtshalber nichts Älteres übernehmen
            if date is not None and date < cutoff:
                return {keys[num] for num in numbers[: index + 1]}
        return set()

    def check(self) -> dict[str, Any]:
        try:
            pop = self._open()
            try:
                count, _ = pop.stat()
            finally:
                _quit(pop)
        except ChannelError:
            raise
        except POP3_ERRORS as exc:
            raise ChannelError(POP3_FAILED) from exc
        return {"ok": True, "tls": self.last_tls, "messages": int(count), "folders": [], "drafts_folder": None, "sent_folder": None}


def _quit(pop: Any) -> None:
    try:
        pop.quit()  # ohne DELE löscht auch QUIT nichts
    except Exception:  # noqa: BLE001
        try:
            pop.close()
        except Exception:  # noqa: BLE001
            pass


__all__ = ["POP3_FAILED", "Pop3Source", "uidl_key"]
