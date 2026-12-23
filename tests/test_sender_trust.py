"""Absender-Vertrauen: eigene DKIM-, SPF- und DMARC-Prüfung, S/MIME, Ähnlichkeit, Transport.

Alles ohne Netz: DNS kommt aus einem StaticResolver, Schlüssel und Zertifikate entstehen im Test.
"""
from __future__ import annotations

import email

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.serialization import pkcs7

from backend.app.security import received, sender_trust, smime, spf
from backend.app.security.dns import CachingResolver, StaticResolver

from .crypto_helpers import certificate, dkim_keypair, dkim_sign, make_ca, name, rsa_key

POSTFIX_TLS13 = ("from mail.kunde.de (mail.kunde.de [203.0.113.5]) (using TLSv1.3 with cipher "
                 "TLS_AES_256_GCM_SHA384 (256/256 bits)) by mx.inbound.test (Postfix) with ESMTPS id A1; "
                 "Mon, 1 Jan 2026 10:00:00 +0100")


def raw_mail(*, sender: str = "Kunde <info@kunde.de>", received_line: str = POSTFIX_TLS13, extra: str = "",
             body: str = "Hallo, bitte um Rueckruf.") -> bytes:
    return (f"Received: {received_line}\r\nFrom: {sender}\r\nTo: posteingang@inbound.test\r\nSubject: Test\r\n"
            f"Message-ID: <1@kunde.de>\r\n{extra}\r\n{body}\r\n").encode()


@pytest.fixture(scope="module")
def keys():
    return dkim_keypair()


def dns_for(public: str, *, dmarc: str = "v=DMARC1; p=reject", spf_record: str = "v=spf1 ip4:203.0.113.0/24 -all"):
    return StaticResolver({
        ("sel._domainkey.kunde.de", "TXT"): [f"v=DKIM1; k=rsa; p={public}"],
        ("_dmarc.kunde.de", "TXT"): [dmarc],
        ("kunde.de", "TXT"): [spf_record],
    })


def codes(report) -> set[str]:
    return {r.code for r in report.reasons}


def test_valid_dkim_spf_dmarc_is_trusted(keys):
    private, public = keys
    signed = dkim_sign(raw_mail(), domain="kunde.de", selector="sel", private=private)
    report = sender_trust.assess(signed, known_domains={"kunde.de"}, resolver=dns_for(public))
    assert report.level == "trusted" and report.label == "vertrauenswürdig"
    assert {"dkim_aligned", "dmarc_pass", "tls13"} <= codes(report)
    # SPF ohne vertrauenswürdigen Kopf: nicht prüfbar, nicht gewertet; eigene Rechnung nur als Schätzung
    assert "spf_pass" not in codes(report) and report.checks["spf"]["result"] == "not_checked"
    assert report.checks["spf"]["estimate"]["result"] == "pass"
    assert report.checks["dkim"]["signatures"][0]["result"] == "pass"
    assert report.checks["dmarc"]["policy"] == "reject"
    assert report.to_dict()["review_required"] is False


def test_broken_dkim_is_reported_negative(keys):
    private, public = keys
    signed = dkim_sign(raw_mail(), domain="kunde.de", selector="sel", private=private)
    tampered = signed.replace(b"Rueckruf", b"Ueberweisung")
    report = sender_trust.assess(tampered, known_domains={"kunde.de"}, resolver=dns_for(public))
    assert "dkim_invalid" in codes(report)
    assert report.checks["dkim"]["signatures"][0]["result"] == "fail"
    # Ohne gültige Signatur: insgesamt nicht vertrauenswürdig
    assert report.level != "trusted"


TRUSTED_AR = "Authentication-Results: mx.inbound.test; spf=fail smtp.mailfrom=info@kunde.de; dkim=none\r\n"


def test_spoofed_sender_failing_dmarc_reject_is_suspicious(keys):
    _, public = keys
    spoofed = raw_mail(received_line=POSTFIX_TLS13.replace("203.0.113.5", "198.51.100.9"), extra=TRUSTED_AR)
    report = sender_trust.assess(spoofed, known_domains={"kunde.de"}, resolver=dns_for(public),
                                 trusted_authserv_ids={"mx.inbound.test"})
    assert report.checks["spf"]["result"] == "fail" and report.checks["spf"]["source"] == "authentication-results"
    assert report.checks["dmarc"]["result"] == "fail"
    assert report.level == "suspicious" and report.to_dict()["review_required"]
    assert any("DMARC" in r.text for r in report.reasons)


def test_dmarc_none_policy_counts_less(keys):
    _, public = keys
    spoofed = raw_mail(received_line=POSTFIX_TLS13.replace("203.0.113.5", "198.51.100.9"), extra=TRUSTED_AR)
    trusted = {"mx.inbound.test"}
    strict = sender_trust.assess(spoofed, known_domains={"kunde.de"}, resolver=dns_for(public),
                                 trusted_authserv_ids=trusted)
    lax = sender_trust.assess(spoofed, known_domains={"kunde.de"},
                              resolver=dns_for(public, dmarc="v=DMARC1; p=none"), trusted_authserv_ids=trusted)
    assert lax.score > strict.score
    assert "dmarc_fail_none" in codes(lax) and "dmarc_fail_enforced" in codes(strict)


def test_dns_timeout_degrades_to_not_checkable():
    resolver = StaticResolver(failing={"kunde.de", "_dmarc.kunde.de", "_mta-sts.kunde.de", "_smtp._tls.kunde.de",
                                       "default._bimi.kunde.de"})
    report = sender_trust.assess(raw_mail(), known_domains={"kunde.de"}, resolver=resolver)
    # Nicht prüfbar ist nicht verdächtig: keine Pflicht zur Prüfung
    assert report.level in ("normal", "trusted")
    assert report.checks["spf"]["estimate"]["result"] == "temperror"
    assert report.checks["dmarc"]["result"] == "temperror"
    assert report.to_dict()["review_required"] is False


def test_spoofed_sender_without_trusted_header_is_not_negative(keys):
    """Ohne vertrauenswürdigen Kopf ist SPF nicht prüfbar: kein Minus, DMARC unbestimmt."""
    _, public = keys
    spoofed = raw_mail(received_line=POSTFIX_TLS13.replace("203.0.113.5", "198.51.100.9"))
    report = sender_trust.assess(spoofed, known_domains={"kunde.de"}, resolver=dns_for(public))
    assert report.checks["spf"]["result"] == "not_checked"
    assert report.checks["spf"]["estimate"]["result"] == "fail"  # nur Hinweis
    assert report.checks["dmarc"]["result"] == "not_checked"
    assert not {"spf_fail", "dmarc_fail_enforced"} & codes(report)


def test_caching_resolver_remembers_answers_and_failures():
    inner = StaticResolver({("kunde.de", "TXT"): ["v=spf1 -all"]}, failing={"kaputt.de"})
    cache = CachingResolver(inner, 3600)
    for _ in range(3):
        assert cache.query("kunde.de", "TXT").records == ["v=spf1 -all"]
        assert cache.query("kaputt.de", "TXT") is None  # nicht prüfbar
    assert inner.queries.count(("kunde.de", "TXT")) == 1
    assert inner.queries.count(("kaputt.de", "TXT")) == 1


def test_only_sender_domains_are_queried(keys):
    _, public = keys
    resolver = dns_for(public)
    sender_trust.assess(raw_mail(body="Siehe https://tracker.example.net/x"), resolver=resolver)
    assert {q[0].split("._domainkey.")[-1].removeprefix("_dmarc.").removeprefix("_mta-sts.")
            .removeprefix("_smtp._tls.").removeprefix("default._bimi.") for q in resolver.queries} <= {"kunde.de"}


def test_posture_reads_mta_sts_bimi_and_dnssec(keys):
    _, public = keys
    resolver = dns_for(public)
    resolver.records[("_mta-sts.kunde.de", "TXT")] = ["v=STSv1; id=2026"]
    resolver.records[("_smtp._tls.kunde.de", "TXT")] = ["v=TLSRPTv1; rua=mailto:tls@kunde.de"]
    resolver.records[("default._bimi.kunde.de", "TXT")] = ["v=BIMI1; l=https://kunde.de/logo.svg; a=https://kunde.de/vmc.pem"]
    resolver.authenticated.add("_dmarc.kunde.de")
    posture = sender_trust.assess(raw_mail(), resolver=resolver).checks["posture"]
    assert posture["mta_sts"] and posture["tls_rpt"]
    assert posture["bimi"] == "mit Markenzertifikat (angegeben, nicht geprüft)"
    assert posture["dnssec"] is True
    assert posture["dmarc"] == "reject"


@pytest.mark.parametrize("domain,known,kind", [
    ("rnicrosoft.com", {"microsoft.com"}, "confusable"),
    ("xn--pple-43d.com", {"apple.com"}, "confusable"),
    ("muller-versicherung.de", {"mueller-versicherung.de"}, "edit"),
])
def test_lookalike_domains(domain, known, kind):
    hit = sender_trust.lookalike_of(domain, known)
    assert hit is not None and hit[1] == kind


def test_identical_and_unrelated_domains_are_no_lookalikes():
    assert sender_trust.lookalike_of("sparkasse.de", {"sparkasse.de"}) is None
    assert sender_trust.lookalike_of("kunde.de", {"beispiel-versicherung.de"}) is None


def test_lookalike_of_own_domain_and_reply_to_mismatch():
    raw = raw_mail(sender="Buchhaltung <buchhaltung@inbound-tesst.de>",
                   extra="Reply-To: zahlung@andere-domain.example\r\n")
    report = sender_trust.assess(raw, own_domains={"inbound-test.de"}, resolver=StaticResolver())
    assert {"lookalike", "reply_to_differs"} <= codes(report)
    assert report.level in ("caution", "suspicious")


def test_display_name_with_other_address():
    raw = raw_mail(sender='"ceo@kunde-ag.de" <angreifer@freemail.example>')
    report = sender_trust.assess(raw, resolver=StaticResolver())
    assert "display_name_mismatch" in codes(report)


def test_first_contact_is_noted_but_not_suspicious():
    report = sender_trust.assess(raw_mail(), known_domains=set(), resolver=StaticResolver())
    assert "first_contact" in codes(report) and report.level == "normal"


@pytest.mark.parametrize("mailfrom", ["kunde.de", "rechnung@kunde.de", '"rechnung@kunde.de"'])
def test_reported_spf_domain_with_and_without_local_part(mailfrom):
    """smtp.mailfrom darf eine Adresse oder nur eine Domain sein (RFC 8601)."""
    extra = f"Authentication-Results: mx.inbound.test; spf=pass smtp.mailfrom={mailfrom}; dkim=none\r\n"
    raw = raw_mail(received_line="from [10.0.0.5] by mx.inbound.test with LMTP", extra=extra)
    result = sender_trust.assess(raw, resolver=StaticResolver(), trusted_authserv_ids={"mx.inbound.test"})
    assert result.checks["reported"]["spf_domain"] == "kunde.de"
    assert result.checks["spf"]["aligned"] is True


def test_authentication_results_count_only_from_trusted_server():
    extra = ("Authentication-Results: mx.inbound.test; dkim=pass header.d=kunde.de; spf=pass; dmarc=pass\r\n"
             "Received-SPF: pass (gefälscht)\r\n")
    raw = raw_mail(received_line="from [10.0.0.5] by mx.inbound.test with LMTP", extra=extra)
    # Standard: keine Kennung eingetragen, also zählt kein Kopf (auch nicht Received-SPF)
    untrusted = sender_trust.assess(raw, resolver=StaticResolver())
    assert untrusted.checks["reported"] is None
    assert untrusted.checks["reported_untrusted"] == ["mx.inbound.test"]
    assert not {"reported_pass", "dmarc_pass", "spf_pass"} & codes(untrusted)
    # Ein Absender kann einen Kopf mit fremder Kennung mitschicken: zählt nicht
    forged = sender_trust.assess(raw, resolver=StaticResolver(), trusted_authserv_ids={"mx.posteo.de"})
    assert forged.checks["reported"] is None
    trusted = sender_trust.assess(raw, resolver=StaticResolver(), trusted_authserv_ids={"MX.inbound.test"})
    assert trusted.checks["reported"]["dmarc"] == "pass" and trusted.checks["spf"]["result"] == "pass"
    assert trusted.score > untrusted.score


# Transport (Received-Kette) -------------------------------------------------------------
RECEIVED = {
    "postfix": (POSTFIX_TLS13, "TLS1.3", "TLS_AES_256_GCM_SHA384"),
    "exim": ("from mail.example.com ([198.51.100.7] helo=mail.example.com) by mx.inbound.test with esmtps "
             "(TLS1.2) tls TLS_ECDHE_RSA_WITH_AES_256_GCM_SHA384 (Exim 4.96) id 1abc; Mon, 1 Jan 2026 10:00:00 +0000",
             "TLS1.2", None),
    "m365": ("from EUR05-AM6-obe.outbound.protection.outlook.com (2a01:111:f400:7e1b::200) by mx.inbound.test "
             "with Microsoft SMTP Server (version=TLS1_2, cipher=TLS_ECDHE_RSA_WITH_AES_256_GCM_SHA384) id 15.20; "
             "Mon, 1 Jan 2026 10:00:00 +0000", "TLS1.2", None),
    "gmail": ("from mail-sor-f41.google.com (mail-sor-f41.google.com. [209.85.220.41]) by mx.google.com with SMTPS "
              "id x1sor; Mon, 01 Jan 2026 01:00:00 -0800 (PST)", "unknown", None),
    "plain": ("from old.example.org (old.example.org [192.0.2.44]) by mx.inbound.test with ESMTP id 9; "
              "Mon, 1 Jan 2026 10:00:00 +0000", "none", None),
}


@pytest.mark.parametrize("key", sorted(RECEIVED))
def test_received_formats(key):
    header, version, cipher = RECEIVED[key]
    hop = received.parse_hop(header)
    assert hop.tls == version
    if cipher:
        assert hop.cipher == cipher


def test_weakest_external_hop_and_plaintext_is_negative():
    hops = received.parse_chain([
        "from [10.0.0.5] by mx.inbound.test with LMTP; Mon, 1 Jan 2026 10:00:01 +0000",
        RECEIVED["plain"][0],
    ])
    summary = received.transport(hops)
    assert summary.weakest == "none"
    report = sender_trust.assess(raw_mail(received_line=RECEIVED["plain"][0]), resolver=StaticResolver())
    assert any(r.text == "Mail wurde unverschlüsselt übertragen" for r in report.reasons)


def test_connecting_ip_skips_internal_hops():
    hops = received.parse_chain([
        "from [10.0.0.5] by mx.inbound.test with LMTP; Mon, 1 Jan 2026 10:00:01 +0000",
        POSTFIX_TLS13,
    ])
    assert received.connecting_ip(hops) == "203.0.113.5"


# SPF ------------------------------------------------------------------------------------
def test_spf_evaluator_includes_and_lookup_limit():
    resolver = StaticResolver({
        ("kunde.de", "TXT"): ["v=spf1 include:_spf.versand.example -all"],
        ("_spf.versand.example", "TXT"): ["v=spf1 ip4:198.51.100.0/24 ~all"],
        ("schleife.example", "TXT"): ["v=spf1 include:schleife.example -all"],
    })
    assert spf.evaluate("kunde.de", "198.51.100.20", resolver).result == "pass"
    assert spf.evaluate("kunde.de", "203.0.113.1", resolver).result == "fail"
    assert spf.evaluate("schleife.example", "203.0.113.1", resolver).result == "permerror"
    assert spf.evaluate("ohne-eintrag.example", "203.0.113.1", resolver).result == "none"


# S/MIME ---------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def smime_mail():
    ca, ca_key = make_ca("Test S/MIME CA")
    key = rsa_key()
    leaf = certificate(name("Kunde", "Kunde AG"), key, ca.subject, ca_key, email="kunde@example.org")
    body = b"Content-Type: text/plain\r\n\r\nHallo, bitte Rueckruf.\r\n"
    signed = (pkcs7.PKCS7SignatureBuilder().set_data(body).add_signer(leaf, key, hashes.SHA256())
              .sign(serialization.Encoding.SMIME, [pkcs7.PKCS7Options.DetachedSignature]))
    return b"From: Kunde <kunde@example.org>\r\nSubject: Test\r\n" + signed, ca


def test_smime_valid_signature_and_chain(smime_mail):
    raw, ca = smime_mail
    result = smime.check(email.message_from_bytes(raw), raw, "kunde@example.org", roots=(ca,))
    assert result.signed and result.valid and result.chain_trusted and result.matches_from
    assert result.signer_org == "Kunde AG"


def test_smime_tampered_content_is_invalid(smime_mail):
    raw, ca = smime_mail
    tampered = raw.replace(b"Rueckruf", b"Rueckrux")
    result = smime.check(email.message_from_bytes(tampered), tampered, "kunde@example.org", roots=(ca,))
    assert result.valid is False and "verändert" in (result.error or "")


def test_smime_unknown_root_and_other_sender(smime_mail):
    raw, _ = smime_mail
    result = smime.check(email.message_from_bytes(raw), raw, "chef@example.org", roots=())
    assert result.valid and result.chain_trusted is False and result.matches_from is False


def test_smime_contributes_to_trust(smime_mail):
    raw, ca = smime_mail
    report = sender_trust.assess(raw, resolver=StaticResolver(), roots=(ca,))
    assert "smime_valid" in codes(report)


def test_pgp_is_only_noted():
    raw = raw_mail(body="-----BEGIN PGP SIGNED MESSAGE-----\r\nHash: SHA256\r\n\r\nHallo\r\n"
                        "-----BEGIN PGP SIGNATURE-----\r\nabc\r\n-----END PGP SIGNATURE-----")
    report = sender_trust.assess(raw, resolver=StaticResolver())
    assert report.checks["smime"]["kind"] == "pgp"


def test_mailbox_setting_for_trusted_server_reaches_the_check(client, admin_headers, monkeypatch):
    from backend.app.channels import imap as imap_channel
    from backend.app.db import Job, get_session

    from .fake_mail import FakeImap, mail
    from .test_replies import ingest_from_mailbox, setup_mailbox

    raw = b"Authentication-Results: mx.posteo.de; dkim=pass header.d=example.org; dmarc=pass\r\n" + mail(1)
    monkeypatch.setattr(imap_channel, "open_imap", FakeImap({1: raw}))
    mailbox_id = setup_mailbox(client, admin_headers, "read_only")
    bad = client.patch(f"/mailboxes/{mailbox_id}", headers=admin_headers,
                       json={"trusted_authserv_ids": ["mx.posteo.de; dkim=pass"]})
    assert bad.status_code == 422
    ok = client.patch(f"/mailboxes/{mailbox_id}", headers=admin_headers, json={"trusted_authserv_ids": [" MX.posteo.de "]})
    assert ok.status_code == 200 and ok.json()["trusted_authserv_ids"] == ["mx.posteo.de"]
    job_id = ingest_from_mailbox(mailbox_id)
    with get_session() as session:
        trust = session.get(Job, job_id).security["sender_trust"]
    assert trust["checks"]["reported"]["authserv_id"] == "mx.posteo.de"
    assert "dmarc_pass" in {r["code"] for r in trust["reasons"]}
