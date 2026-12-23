"""Schlüssel und Zertifikate, die nur im Test entstehen (nie Schlüssel echter Domains einchecken)."""
from __future__ import annotations

import base64
import datetime

import dkim
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

NOW = datetime.datetime.now(datetime.timezone.utc)


def rsa_key(bits: int = 2048):
    return rsa.generate_private_key(public_exponent=65537, key_size=bits)


def dkim_keypair() -> tuple[bytes, str]:
    """(privater Schlüssel als PEM, öffentlicher Teil für den DNS-Eintrag p=)."""
    key = rsa_key()
    private = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                serialization.NoEncryption())
    public = base64.b64encode(key.public_key().public_bytes(serialization.Encoding.DER,
                                                            serialization.PublicFormat.SubjectPublicKeyInfo)).decode()
    return private, public


def dkim_sign(raw: bytes, *, domain: str, selector: str, private: bytes) -> bytes:
    """Signiert Kopf (From, To, Subject) und Text; Received-Zeilen davor bleiben unsigniert."""
    head, sep, rest = raw.partition(b"\r\nFrom:")
    message = b"From:" + rest
    signature = dkim.sign(message, selector.encode(), domain.encode(), private,
                          include_headers=[b"from", b"to", b"subject"])
    return head + b"\r\n" + signature + message


def name(common: str, org: str | None = None) -> x509.Name:
    attrs = [x509.NameAttribute(NameOID.COMMON_NAME, common)]
    if org:
        attrs.append(x509.NameAttribute(NameOID.ORGANIZATION_NAME, org))
    return x509.Name(attrs)


def certificate(subject: x509.Name, key, issuer: x509.Name, issuer_key, *, ca: bool = False,
                email: str | None = None, dns: str | None = None, days: int = 30) -> x509.Certificate:
    builder = (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer).public_key(key.public_key())
               .serial_number(x509.random_serial_number()).not_valid_before(NOW - datetime.timedelta(days=1))
               .not_valid_after(NOW + datetime.timedelta(days=days))
               .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True))
    if ca:
        builder = (builder.add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False),
                                         critical=True)
                   .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False))
    else:
        names: list[x509.GeneralName] = []
        if email:
            names.append(x509.RFC822Name(email))
        if dns:
            names.append(x509.DNSName(dns))
        usages = [ExtendedKeyUsageOID.EMAIL_PROTECTION] if email else [ExtendedKeyUsageOID.SERVER_AUTH]
        builder = (builder.add_extension(x509.SubjectAlternativeName(names), critical=False)
                   .add_extension(x509.ExtendedKeyUsage(usages), critical=False)
                   .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(issuer_key.public_key()),
                                  critical=False))
    return builder.sign(issuer_key, hashes.SHA256())


def make_ca(label: str = "Test CA"):
    key = ec.generate_private_key(ec.SECP256R1())
    subject = name(label)
    return certificate(subject, key, subject, key, ca=True), key


def pem(cert: x509.Certificate) -> bytes:
    return cert.public_bytes(serialization.Encoding.PEM)


def key_pem(key) -> bytes:
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption())
