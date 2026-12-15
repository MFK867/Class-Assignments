"""Eight dry-run security test cases. Nothing here touches a real cloud account: every control is
exercised against the local prototype. Results are written to results/dry_run_results.json."""
import json
import ssl
import time
from pathlib import Path

import jwt
from cryptography.exceptions import InvalidTag
from fastapi.testclient import TestClient

import nsg_sim
import policy_scan
import secret_scan
import tls_lab
from kms_sim import KeyUnavailable
from secure_api import Services, create_app

HERE = Path(__file__).parent
RESULTS = []


class FakeClock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def new_api():
    clock = FakeClock()
    svc = Services(clock=clock)
    return svc, TestClient(create_app(svc), raise_server_exceptions=False), clock


def bearer(svc, sub, role, mfa=False, **kw):
    return {"Authorization": "Bearer " + svc.tokens.issue(sub, role, mfa=mfa, **kw)}


def record(tid, name, risk, controls, checks):
    """checks: list of (description, bool). Test passes when every check holds."""
    ok = all(c for _, c in checks)
    RESULTS.append({"id": tid, "name": name, "risk_addressed": risk, "controls": controls,
                    "checks_total": len(checks), "checks_passed": sum(1 for _, c in checks if c),
                    "passed": ok, "details": [{"check": d, "ok": c} for d, c in checks]})
    print(f"{tid}  {'PASS' if ok else 'FAIL'}  {name}  ({sum(1 for _, c in checks if c)}/{len(checks)} checks)")


def t1_misconfiguration():
    bad = policy_scan.scan(json.load(open(HERE / "infra/insecure_stack.json")))
    good = policy_scan.scan(json.load(open(HERE / "infra/secure_stack.json")))
    rules = {f["rule"] for f in bad}
    expected = {"CS-001", "CS-002", "CS-003", "CS-004", "CS-008", "CS-009", "CS-010", "CS-011", "CS-012"}
    record("T1", "Misconfiguration scan: public bucket, open ports, plaintext listener, weak logging and backups",
           "Misconfiguration", "Policy-as-code scanning; secure baseline; CI gate",
           [("insecure stack raises every expected rule", expected <= rules),
            ("public storage bucket reported as High (CS-001)", any(f["rule"] == "CS-001" and f["severity"] == "High" for f in bad)),
            ("database port open to the internet reported as Critical (CS-004)", any(f["rule"] == "CS-004" and f["severity"] == "Critical" for f in bad)),
            ("secure baseline has zero findings", len(good) == 0)])


def t2_identity():
    bad = policy_scan.scan(json.load(open(HERE / "infra/insecure_stack.json")))
    svc, c, _ = new_api()
    r_no_mfa = c.post("/v1/admin/keys/rotate", headers=bearer(svc, "admin-alice", "admin", mfa=False))
    r_mfa = c.post("/v1/admin/keys/rotate", headers=bearer(svc, "admin-alice", "admin", mfa=True))
    record("T2", "Privileged identity: shared administrator account and MFA for administrative actions",
           "Credential theft; insider misuse", "Individual accounts; MFA; least privilege; audit trail",
           [("shared administrator account reported as Critical (CS-005)", any(f["rule"] == "CS-005" and f["severity"] == "Critical" for f in bad)),
            ("admin accounts without MFA reported (CS-006)", sum(1 for f in bad if f["rule"] == "CS-006") >= 2),
            ("wildcard IAM policy reported (CS-007)", any(f["rule"] == "CS-007" for f in bad)),
            ("admin action without MFA refused (HTTP 403)", r_no_mfa.status_code == 403),
            ("same admin action with MFA accepted (HTTP 200)", r_mfa.status_code == 200)])


def t3_transit():
    pki = tls_lab.tmp_pki()
    checks = []

    def fails(port, **kw):
        try:
            tls_lab.get(port, tls_lab.client_ctx(pki, **kw))
            return False
        except (ssl.SSLError, ConnectionError, OSError):
            return True

    srv, port = tls_lab.start_server(pki, "tls")
    status, ver = tls_lab.get(port, tls_lab.client_ctx(pki))
    checks.append(("TLS 1.3 client with trusted CA succeeds and negotiates TLS 1.3", status == 200 and ver == "TLSv1.3"))
    checks.append(("client limited to TLS 1.2 is refused (no insecure fallback)", fails(port, max_version=ssl.TLSVersion.TLSv1_2)))
    checks.append(("client that does not trust the server's CA rejects the certificate", fails(port, trust="rogue-ca.pem")))
    try:
        tls_lab.get(port)  # plain HTTP to the TLS port
        plain_ok = True
    except Exception:
        plain_ok = False
    checks.append(("plain-text HTTP request to the TLS port gets no answer", not plain_ok))
    srv.shutdown()
    srv, port = tls_lab.start_server(pki, "mtls")
    checks.append(("mutual TLS: client without a certificate is rejected", fails(port)))
    checks.append(("mutual TLS: client certificate from an untrusted CA is rejected", fails(port, cert="rogue-client")))
    st, v = tls_lab.get(port, tls_lab.client_ctx(pki, cert="client"))
    checks.append(("mutual TLS: client with a certificate from the trusted CA is accepted", st == 200 and v == "TLSv1.3"))
    srv.shutdown()
    record("T3", "Encryption in transit: TLS 1.3 only, certificate validation, mutual TLS between services",
           "Interception; insecure APIs", "TLS 1.3; certificate validation; mTLS", checks)


def t4_network():
    rows = [(s, d, p, exp, nsg_sim.evaluate(s, d, p)) for s, d, p, exp in nsg_sim.FLOWS]
    allow = [r for r in rows if r[3] == "allow"]
    deny = [r for r in rows if r[3] == "deny"]
    record("T4", "Network segmentation: five zones with default-deny security groups",
           "Unauthorized network access; lateral movement", "Network security groups; five-zone segmentation",
           [(f"{len(allow)} required flows are allowed", all(r[4] == "allow" for r in allow)),
            (f"{len(deny)} unneeded flows are denied (internet to database, web to database, and others)", all(r[4] == "deny" for r in deny)),
            ("backup zone is unreachable from the internet and from the application zone",
             nsg_sim.evaluate("internet", "backup", 443) == "deny" and nsg_sim.evaluate("app", "backup", 443) == "deny")])


def t5_least_privilege():
    svc, c, _ = new_api()
    payload = {"record_ref": "case-001", "note": "advising note"}
    exp = jwt.encode({"iss": "campus-idp.example", "aud": "secure-portal-api", "sub": "x", "role": "admin", "jti": "abcabcabcabc",
                      "iat": int(time.time()) - 7200, "exp": int(time.time()) - 3600}, svc.tokens.key, algorithm="HS256")
    good = svc.tokens.issue("analyst-1", "analyst")
    tampered = good[:-4] + ("AAAA" if good[-4:] != "AAAA" else "BBBB")
    none_alg = jwt.encode({"sub": "x", "role": "admin"}, key=None, algorithm="none")
    wrong_aud = jwt.encode({"iss": "campus-idp.example", "aud": "other-api", "sub": "x", "role": "admin", "jti": "abcabcabcabc",
                            "iat": int(time.time()), "exp": int(time.time()) + 600}, svc.tokens.key, algorithm="HS256")
    record("T5", "Least privilege and token security: roles, expired, tampered, unsigned and wrong-audience tokens",
           "Unauthorized access; credential theft", "IAM roles (RBAC); short-lived signed tokens",
           [("viewer cannot create a record (403)", c.post("/v1/records", json=payload, headers=bearer(svc, "v1", "viewer")).status_code == 403),
            ("analyst can create a record (201)", c.post("/v1/records", json=payload, headers=bearer(svc, "a1", "analyst")).status_code == 201),
            ("viewer can read it (200)", c.get("/v1/records/case-001", headers=bearer(svc, "v1", "viewer")).status_code == 200),
            ("analyst cannot rotate keys (403)", c.post("/v1/admin/keys/rotate", headers=bearer(svc, "a1", "analyst", mfa=True)).status_code == 403),
            ("no credentials (401)", c.get("/v1/records/case-001").status_code == 401),
            ("expired token (401)", c.get("/v1/records/case-001", headers={"Authorization": "Bearer " + exp}).status_code == 401),
            ("token with altered signature (401)", c.get("/v1/records/case-001", headers={"Authorization": "Bearer " + tampered}).status_code == 401),
            ("unsigned token with alg=none (401)", c.get("/v1/records/case-001", headers={"Authorization": "Bearer " + none_alg}).status_code == 401),
            ("token for a different audience (401)", c.get("/v1/records/case-001", headers={"Authorization": "Bearer " + wrong_aud}).status_code == 401)])


def t6_validation_rate_limit():
    svc, c, clock = new_api()
    h = bearer(svc, "a1", "analyst")
    inj = "'; DROP TABLE records;-- <script>alert(1)</script>"
    r_inj = c.post("/v1/records", json={"record_ref": "case-002", "note": inj}, headers=h)
    r_read = c.get("/v1/records/case-002", headers=h)
    svc2, c2, clock2 = new_api()
    h2 = bearer(svc2, "a2", "analyst")
    codes = [c2.get("/v1/records/none-000", headers=h2).status_code for _ in range(15)]
    clock2.t += 5  # five seconds later the bucket has refilled
    after = c2.get("/v1/records/none-000", headers=h2).status_code
    record("T6", "Input validation and abuse protection: schema checks, injection strings, rate limiting",
           "Insecure APIs; denial of service and abuse", "Input validation; API gateway rate limiting; safe responses",
           [("record reference with path traversal rejected (422)", c.post("/v1/records", json={"record_ref": "../etc/passwd", "note": "x"}, headers=h).status_code == 422),
            ("oversized note (501 characters) rejected (422)", c.post("/v1/records", json={"record_ref": "case-003", "note": "x" * 501}, headers=h).status_code == 422),
            ("missing field rejected (422)", c.post("/v1/records", json={"record_ref": "case-004"}, headers=h).status_code == 422),
            ("injection-style text is stored as inert data and returned unchanged as JSON",
             r_inj.status_code == 201 and r_read.json()["note"] == inj and r_read.headers["content-type"].startswith("application/json")),
            ("security headers present (nosniff, HSTS, no-store)",
             r_read.headers.get("x-content-type-options") == "nosniff" and "max-age" in r_read.headers.get("strict-transport-security", "")
             and r_read.headers.get("cache-control") == "no-store"),
            ("burst of 15 requests: first 10 served (404 = authenticated, not found), last 5 limited (429)",
             codes[:10] == [404] * 10 and codes[10:] == [429] * 5),
            ("after 5 s of quiet the caller is served again", after == 404)])


def t7_at_rest():
    svc, c, _ = new_api()
    secret = "advising note: student needs extension"
    svc.vault.put("case-100", secret)
    row = svc.vault.rows["case-100"]
    stored = row["ct"] + row["wrapped_dk"] + row["nonce"]
    ver_before = row["wrapped_dk"][0]
    tamper_ok = False
    saved = row["ct"]
    row["ct"] = bytes([saved[0] ^ 1]) + saved[1:]
    try:
        svc.vault.get("case-100")
    except InvalidTag:
        tamper_ok = True
    row["ct"] = saved
    svc.vault.put("case-101", "another record")
    swap_ok = False
    svc.vault.rows["case-100"]["wrapped_dk"] = svc.vault.rows["case-101"]["wrapped_dk"]  # data key moved to the wrong record
    try:
        svc.vault.get("case-100")
    except InvalidTag:
        swap_ok = True
    svc.vault.put("case-100", secret)  # restore
    r = c.post("/v1/admin/keys/rotate", headers=bearer(svc, "admin-alice", "admin", mfa=True))
    readable = svc.vault.get("case-100") == secret
    ver_after = svc.vault.rows["case-100"]["wrapped_dk"][0]
    svc.kms.delete_key("cmk-records")
    lost = False
    try:
        svc.vault.get("case-100")
    except KeyUnavailable:
        lost = True
    record("T7", "Encryption at rest and key lifecycle: envelope encryption, tamper detection, rotation, key loss",
           "Data loss or leakage", "AES-256-GCM; KMS-managed keys; rotation; key policy; backups of keys",
           [("stored bytes do not contain the plain text", secret.encode() not in stored),
            ("modified ciphertext is detected and refused", tamper_ok),
            ("data key moved to another record is refused (encryption context)", swap_ok),
            ("key rotation re-wraps data keys (version 1 to 2) and data stays readable", r.status_code == 200 and ver_before == 1 and ver_after == 2 and readable),
            ("deleting the master key makes the data unrecoverable (why key backup and deletion controls matter)", lost)])


def t8_incident_and_audit():
    before = secret_scan.scan_dir(HERE / "sample_repo/before")
    after = secret_scan.scan_dir(HERE / "sample_repo/after")
    leaked = "svc_live_9Fq2LmX8aTzR4vBn7KdQ"
    svc, c, _ = new_api()
    svc.service_keys.register("svc-portal-sync", leaked, role="analyst")
    pre = c.get("/v1/records/none-000", headers={"x-api-key": leaked}).status_code
    revoked = svc.service_keys.revoke("svc-portal-sync")
    post = c.get("/v1/records/none-000", headers={"x-api-key": leaked}).status_code
    admin = bearer(svc, "admin-alice", "admin", mfa=True)
    verify_ok = c.get("/v1/admin/audit/verify", headers=admin).json()
    raw_log = json.dumps(svc.audit.entries)
    entries = json.loads(raw_log)
    entries[0]["outcome"] = "ok"  # attacker rewrites history
    tamper_flag, tamper_at = svc.audit.verify(entries)
    deleted = entries[:1] + entries[2:] if len(entries) > 2 else entries
    del_flag, _ = svc.audit.verify(deleted)
    record("T8", "Incident drill: exposed API key found, revoked, misuse blocked, audit trail intact and tamper-evident",
           "Credential theft; insider and supply-chain threats", "Secret scanning; revoke/rotate; audit logging; log integrity",
           [("secret scan finds the hard-coded key and the cloud access key in the pre-incident repository", len(before) >= 2),
            ("scan output is masked (the key itself is not repeated)", all(leaked not in json.dumps(h) for h in before)),
            ("exposed key works before revocation (the attack window)", pre == 404),
            ("key revoked", revoked),
            ("revoked key refused afterwards (401)", post == 401),
            ("remediated repository scans clean", len(after) == 0),
            ("audit chain intact and the denial is recorded", verify_ok["intact"] and any(e["outcome"] == "denied" for e in svc.audit.entries)),
            ("no secret value appears anywhere in the audit log", leaked not in raw_log),
            ("edited log entry detected by hash chain", (not tamper_flag) and tamper_at == 0),
            ("deleted log entry detected by hash chain", not del_flag)])


if __name__ == "__main__":
    for t in (t1_misconfiguration, t2_identity, t3_transit, t4_network, t5_least_privilege, t6_validation_rate_limit, t7_at_rest, t8_incident_and_audit):
        t()
    passed = sum(r["passed"] for r in RESULTS)
    total_checks = sum(r["checks_total"] for r in RESULTS)
    ok_checks = sum(r["checks_passed"] for r in RESULTS)
    print(f"\n{passed}/{len(RESULTS)} test cases passed; {ok_checks}/{total_checks} individual checks passed")
    out = HERE / "results"
    out.mkdir(exist_ok=True)
    bad = policy_scan.scan(json.load(open(HERE / "infra/insecure_stack.json")))
    good = policy_scan.scan(json.load(open(HERE / "infra/secure_stack.json")))
    json.dump({"tests": RESULTS, "summary": {"cases_passed": passed, "cases": len(RESULTS), "checks_passed": ok_checks, "checks": total_checks},
               "scan_before": policy_scan.summarize(bad), "scan_after": policy_scan.summarize(good),
               "findings_before": bad}, open(out / "dry_run_results.json", "w"), indent=1)
    raise SystemExit(0 if passed == len(RESULTS) else 1)
