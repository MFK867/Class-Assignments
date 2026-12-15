"""What do the controls cost? (1) transport: plain HTTP vs TLS 1.3 vs mutual TLS, with a new
connection per request and with a reused connection; (2) application controls: time per
request with and without authentication, RBAC, rate limiting, encryption and audit logging;
(3) micro-costs of single operations. Everything runs on one machine over loopback."""
import http.client
import json
import statistics
import time
from pathlib import Path

import jwt
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import FastAPI
from fastapi.testclient import TestClient

import tls_lab
from audit_log import AuditLog
from secure_api import Services, create_app

N, WARM = 200, 10
OUT = Path(__file__).parent / "results"
OUT.mkdir(exist_ok=True)


def pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p / 100 * (len(xs) - 1))))]


def stats(ms):
    return {"p50": round(pct(ms, 50), 3), "p95": round(pct(ms, 95), 3), "mean": round(statistics.mean(ms), 3)}


def timed(fn, n=N, warm=WARM):
    for _ in range(warm):
        fn()
    out = []
    for _ in range(n):
        t = time.perf_counter()
        fn()
        out.append((time.perf_counter() - t) * 1000)
    return out


def transport():
    pki = tls_lab.tmp_pki()
    res = {}
    for mode in ("plain", "tls", "mtls"):
        srv, port = tls_lab.start_server(pki, mode)
        ctx = None if mode == "plain" else tls_lab.client_ctx(pki, cert="client" if mode == "mtls" else None)
        res[mode] = {"new_connection": stats(timed(lambda: tls_lab.get(port, ctx)))}
        conn = (http.client.HTTPConnection("127.0.0.1", port) if ctx is None
                else http.client.HTTPSConnection("localhost", port, context=ctx))
        res[mode]["reused_connection"] = stats(timed(lambda: tls_lab.get(port, conn=conn)))
        conn.close()
        srv.shutdown()
    return res


def application():
    bare = FastAPI()

    @bare.get("/records/{ref}")
    def bare_read(ref: str):
        return {"record_ref": ref, "note": "advising note"}

    svc = Services(clock=time.monotonic)
    svc.limiter.capacity, svc.limiter.rate = 10**9, 10**9  # keep the limiter in the path but never block
    app = create_app(svc)
    svc.vault.put("case-1", "advising note")
    h = {"Authorization": "Bearer " + svc.tokens.issue("analyst-1", "analyst", ttl=3600)}
    cb, cs = TestClient(bare), TestClient(app)
    a = timed(lambda: cb.get("/records/case-1"), n=300)
    b = timed(lambda: cs.get("/v1/records/case-1", headers=h), n=300)
    return {"bare_route": stats(a), "all_controls": stats(b), "added_p50_ms": round(pct(b, 50) - pct(a, 50), 3)}


def micro():
    svc = Services()
    tok = svc.tokens.issue("u", "analyst")
    key = AESGCM.generate_key(256)
    aes = AESGCM(key)
    msg = b"x" * 1024
    log = AuditLog()

    def us(fn, n=2000):
        for _ in range(50):
            fn()
        t = time.perf_counter()
        for _ in range(n):
            fn()
        return round((time.perf_counter() - t) / n * 1e6, 1)

    return {"jwt_verify_us": us(lambda: svc.tokens.verify(tok)),
            "aes256gcm_encrypt_1kb_us": us(lambda: aes.encrypt(b"\0" * 12, msg, None)),
            "audit_append_hash_us": us(lambda: log.append("u", "read_record", "r1", "ok")),
            "envelope_put_get_us": us(lambda: (svc.vault.put("r", "note"), svc.vault.get("r")), n=500)}


if __name__ == "__main__":
    out = {"setup": {"requests_per_target": N, "warmup": WARM, "host": "single machine, loopback, CPU only",
                     "note": "TLS certificates are ECDSA P-256 from a private lab CA"},
           "transport_ms": transport(), "application_ms": application(), "micro": micro()}
    json.dump(out, open(OUT / "benchmark_results.json", "w"), indent=1)
    t = out["transport_ms"]
    for m in t:
        print(f'{m:6} new conn p50 {t[m]["new_connection"]["p50"]:7.3f} p95 {t[m]["new_connection"]["p95"]:7.3f} | reused p50 {t[m]["reused_connection"]["p50"]:6.3f} p95 {t[m]["reused_connection"]["p95"]:6.3f}')
    print("application:", out["application_ms"])
    print("micro:", out["micro"])
