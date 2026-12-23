"""S/MIME-Signaturen prüfen (multipart/signed mit application/pkcs7-signature).

cryptography kann PKCS#7 erzeugen, aber nicht prüfen. Deshalb liest ein kleiner DER-Leser die
SignedData-Struktur (RFC 5652): Zertifikate, signierte Attribute, Prüfsumme und Signatur.
Geprüft werden: Prüfsumme des Inhalts (messageDigest), Signatur über die signierten Attribute mit
dem Schlüssel des Unterzeichners, Zertifikatskette gegen die CA-Liste des Systems und ob die
E-Mail-Adresse im Zertifikat zum Absender passt. RSA-PSS und Signaturen ohne signierte Attribute
werden als "nicht prüfbar" gemeldet. PGP-Signaturen werden nur erkannt.
"""
from __future__ import annotations

import logging
import re
import ssl
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from email.message import Message
from functools import lru_cache

from cryptography import x509
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.hazmat.primitives.serialization import pkcs7
from cryptography.x509.oid import ExtensionOID, NameOID

logger = logging.getLogger(__name__)

MAX_SIGNATURE_BYTES = 200_000
_HASHES = {
    "2.16.840.1.101.3.4.2.1": hashes.SHA256, "2.16.840.1.101.3.4.2.2": hashes.SHA384,
    "2.16.840.1.101.3.4.2.3": hashes.SHA512, "1.3.14.3.2.26": hashes.SHA1,
}
_SIG_HASH = {
    "1.2.840.113549.1.1.11": hashes.SHA256, "1.2.840.113549.1.1.12": hashes.SHA384,
    "1.2.840.113549.1.1.13": hashes.SHA512, "1.2.840.113549.1.1.5": hashes.SHA1,
    "1.2.840.10045.4.3.2": hashes.SHA256, "1.2.840.10045.4.3.3": hashes.SHA384, "1.2.840.10045.4.3.4": hashes.SHA512,
}
_RSA = "1.2.840.113549.1.1.1"
_MESSAGE_DIGEST = "1.2.840.113549.1.9.4"


@dataclass
class SmimeResult:
    signed: bool = False
    kind: str | None = None  # smime | pgp
    valid: bool | None = None  # None: nicht prüfbar
    chain_trusted: bool | None = None
    signer_email: str | None = None
    signer_org: str | None = None
    not_after: str | None = None
    matches_from: bool | None = None
    error: str | None = None
    emails: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        data = asdict(self)
        data.pop("emails")
        return data


# DER ------------------------------------------------------------------------------------------
class _DerError(ValueError):
    pass


def _tlv(data: bytes, pos: int) -> tuple[int, int, int, int]:
    """(Tag, Anfang des Inhalts, Ende des Inhalts, Anfang des Elements)."""
    if pos + 2 > len(data):
        raise _DerError("zu kurz")
    start, tag = pos, data[pos]
    length = data[pos + 1]
    pos += 2
    if length & 0x80:
        count = length & 0x7F
        if count == 0 or count > 4 or pos + count > len(data):
            raise _DerError("Länge")
        length = int.from_bytes(data[pos:pos + count], "big")
        pos += count
    if pos + length > len(data):
        raise _DerError("Länge")
    return tag, pos, pos + length, start


def _children(data: bytes, start: int, end: int) -> list[tuple[int, int, int, int]]:
    out, pos = [], start
    while pos < end:
        item = _tlv(data, pos)
        out.append(item)
        pos = item[2]
        if len(out) > 1000:
            raise _DerError("zu viele Elemente")
    return out


def _oid(data: bytes, start: int, end: int) -> str:
    raw = data[start:end]
    if not raw:
        raise _DerError("OID")
    parts = [raw[0] // 40, raw[0] % 40]
    value = 0
    for byte in raw[1:]:
        value = (value << 7) | (byte & 0x7F)
        if not byte & 0x80:
            parts.append(value)
            value = 0
    return ".".join(str(p) for p in parts)


@dataclass
class _Signer:
    serial: int | None
    digest_oid: str
    signed_attrs: bytes | None
    message_digest: bytes | None
    sig_oid: str
    signature: bytes


def _parse_signer(der: bytes) -> _Signer:
    tag, s, e, _ = _tlv(der, 0)  # ContentInfo
    info = _children(der, s, e)
    if len(info) < 2 or info[1][0] != 0xA0:
        raise _DerError("ContentInfo")
    tag, s, e, _ = _tlv(der, info[1][1])  # SignedData
    signed_data = _children(der, s, e)
    signer_set = signed_data[-1]
    if signer_set[0] != 0x31:
        raise _DerError("SignerInfos")
    signers = _children(der, signer_set[1], signer_set[2])
    if not signers:
        raise _DerError("ohne Unterzeichner")
    parts = _children(der, signers[0][1], signers[0][2])
    serial = None
    sid = parts[1]
    if sid[0] == 0x30:
        issuer_serial = _children(der, sid[1], sid[2])
        serial = int.from_bytes(der[issuer_serial[1][1]:issuer_serial[1][2]], "big", signed=True)
    digest_alg = _children(der, parts[2][1], parts[2][2])
    digest_oid = _oid(der, digest_alg[0][1], digest_alg[0][2])
    index = 3
    signed_attrs = message_digest = None
    if parts[index][0] == 0xA0:
        attrs = parts[index]
        signed_attrs = b"\x31" + der[attrs[3] + 1:attrs[2]]
        for attr in _children(der, attrs[1], attrs[2]):
            items = _children(der, attr[1], attr[2])
            if _oid(der, items[0][1], items[0][2]) == _MESSAGE_DIGEST:
                values = _children(der, items[1][1], items[1][2])
                message_digest = der[values[0][1]:values[0][2]]
        index += 1
    sig_alg = _children(der, parts[index][1], parts[index][2])
    sig_oid = _oid(der, sig_alg[0][1], sig_alg[0][2])
    signature = der[parts[index + 1][1]:parts[index + 1][2]]
    return _Signer(serial, digest_oid, signed_attrs, message_digest, sig_oid, signature)


# Zertifikate ------------------------------------------------------------------------------------
@lru_cache(maxsize=1)
def system_roots() -> tuple[x509.Certificate, ...]:
    paths = ssl.get_default_verify_paths()
    for candidate in (paths.cafile, paths.openssl_cafile):
        if candidate:
            try:
                with open(candidate, "rb") as handle:
                    return tuple(x509.load_pem_x509_certificates(handle.read()))
            except (OSError, ValueError):
                continue
    try:
        import certifi

        with open(certifi.where(), "rb") as handle:
            return tuple(x509.load_pem_x509_certificates(handle.read()))
    except (ImportError, OSError, ValueError):
        return ()


def _emails(cert: x509.Certificate) -> list[str]:
    found = []
    try:
        san = cert.extensions.get_extension_for_oid(ExtensionOID.SUBJECT_ALTERNATIVE_NAME).value
        found += [v.lower() for v in san.get_values_for_type(x509.RFC822Name)]
    except x509.ExtensionNotFound:
        pass
    found += [a.value.lower() for a in cert.subject.get_attributes_for_oid(NameOID.EMAIL_ADDRESS)]
    return found


def _chain_ok(leaf: x509.Certificate, others: list[x509.Certificate], roots: tuple[x509.Certificate, ...]) -> bool:
    if not roots:
        return False
    try:
        from cryptography.x509.verification import ExtensionPolicy, PolicyBuilder, Store

        builder = PolicyBuilder().store(Store(list(roots))).time(datetime.now(timezone.utc))
        builder = builder.extension_policies(ca_policy=ExtensionPolicy.webpki_defaults_ca(),
                                             ee_policy=ExtensionPolicy.permit_all())
        builder.build_client_verifier().verify(leaf, others)
        return True
    except Exception as exc:  # noqa: BLE001 - jede Abweichung heißt: Kette nicht vertrauenswürdig
        logger.debug("S/MIME-Kette nicht gültig: %s", exc.__class__.__name__)
        return False


def _verify_signature(signer: _Signer, cert: x509.Certificate, content: bytes) -> str | None:
    """None bei Erfolg, sonst Grund."""
    hash_cls = _HASHES.get(signer.digest_oid)
    if hash_cls is None:
        return "Prüfsummenverfahren nicht unterstützt"
    if signer.signed_attrs is None or signer.message_digest is None:
        return "Signatur ohne signierte Attribute (nicht prüfbar)"
    digest = hashes.Hash(hash_cls())
    digest.update(content)
    if digest.finalize() != signer.message_digest:
        return "Inhalt wurde nach dem Signieren verändert"
    key = cert.public_key()
    sig_hash = _SIG_HASH.get(signer.sig_oid, hash_cls if signer.sig_oid in (_RSA, "1.2.840.10045.2.1") else None)
    if sig_hash is None:
        return "Signaturverfahren nicht unterstützt"
    try:
        if isinstance(key, rsa.RSAPublicKey):
            key.verify(signer.signature, signer.signed_attrs, padding.PKCS1v15(), sig_hash())
        elif isinstance(key, ec.EllipticCurvePublicKey):
            key.verify(signer.signature, signer.signed_attrs, ec.ECDSA(sig_hash()))
        else:
            return "Schlüsseltyp nicht unterstützt"
    except InvalidSignature:
        return "Signatur ungültig"
    except UnsupportedAlgorithm:
        return "Signaturverfahren nicht unterstützt"
    return None


def _signed_content(raw: bytes, boundary: str) -> bytes | None:
    """Erster Teil von multipart/signed in kanonischer Form (CRLF), genau wie signiert."""
    text = raw.replace(b"\r\n", b"\n")
    marker = b"--" + boundary.encode("latin-1")
    first = text.find(marker + b"\n")
    if first == -1:
        return None
    start = first + len(marker) + 1
    end = text.find(b"\n" + marker, start)
    if end == -1:
        return None
    return text[start:end].replace(b"\n", b"\r\n")


def check(msg: Message, raw: bytes, from_address: str | None,
          roots: tuple[x509.Certificate, ...] | None = None) -> SmimeResult:
    ctype = msg.get_content_type()
    protocol = (msg.get_param("protocol") or "").lower() if msg.is_multipart() else ""
    if ctype == "multipart/signed" and "pgp-signature" in str(protocol):
        return SmimeResult(signed=True, kind="pgp", valid=None, error="PGP-signiert (nicht geprüft)")
    if not (ctype == "multipart/signed" and "pkcs7-signature" in str(protocol)):
        if ctype == "text/plain" and pgp_inline(str(msg.get_payload(decode=False))[:20_000]):
            return SmimeResult(signed=True, kind="pgp", valid=None, error="PGP-signiert (nicht geprüft)")
        return SmimeResult()
    result = SmimeResult(signed=True, kind="smime")
    try:
        parts = msg.get_payload()
        signature_part = next(p for p in parts if p.get_content_type() in (
            "application/pkcs7-signature", "application/x-pkcs7-signature"))
        der = signature_part.get_payload(decode=True) or b""
        if len(der) > MAX_SIGNATURE_BYTES:
            raise _DerError("zu groß")
        content = _signed_content(raw, msg.get_boundary() or "")
        if content is None:
            raise _DerError("Inhalt")
        certs = pkcs7.load_der_pkcs7_certificates(der)
        signer = _parse_signer(der)
    except (StopIteration, _DerError, ValueError, IndexError, TypeError) as exc:
        result.valid = None
        result.error = "Signatur nicht lesbar"
        logger.info("S/MIME nicht lesbar (%s)", exc.__class__.__name__)
        return result
    cert = next((c for c in certs if signer.serial is not None and c.serial_number == signer.serial), None)
    cert = cert or (certs[0] if certs else None)
    if cert is None:
        result.error = "Kein Zertifikat in der Signatur"
        return result
    result.emails = _emails(cert)
    result.signer_email = result.emails[0] if result.emails else None
    orgs = cert.subject.get_attributes_for_oid(NameOID.ORGANIZATION_NAME)
    result.signer_org = str(orgs[0].value)[:200] if orgs else None
    result.not_after = cert.not_valid_after_utc.date().isoformat()
    error = _verify_signature(signer, cert, content)
    if error:
        result.valid = None if "nicht" in error and "verändert" not in error and "ungültig" not in error else False
        result.error = error
        return result
    now = datetime.now(timezone.utc)
    result.valid = cert.not_valid_before_utc <= now <= cert.not_valid_after_utc
    if not result.valid:
        result.error = "Zertifikat abgelaufen oder noch nicht gültig"
    result.chain_trusted = _chain_ok(cert, [c for c in certs if c is not cert], system_roots() if roots is None else roots)
    if from_address:
        result.matches_from = from_address.lower() in result.emails
    return result


_PGP_INLINE = re.compile(r"-----BEGIN PGP SIGNED MESSAGE-----")


def pgp_inline(text: str) -> bool:
    return bool(_PGP_INLINE.search(text or ""))


__all__ = ["SmimeResult", "check", "pgp_inline", "system_roots"]
