"""Secure records API (FastAPI): the application layer of the blueprint.

Controls demonstrated: token or service-key authentication, role-based least privilege,
MFA required for administrative actions, schema validation, per-caller rate limiting,
encryption at rest (envelope encryption), hash-chained audit logging, security headers,
and generic error messages. TLS is terminated in front of the app (see tls_lab.py)."""
import re

import jwt
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from audit_log import AuditLog
from auth import ROLE_RANK, RateLimiter, ServiceKeys, TokenService
from kms_sim import KMSSim, Vault

REF_RE = r"^[A-Za-z0-9_-]{3,32}$"


class RecordIn(BaseModel):
    record_ref: str = Field(pattern=REF_RE)
    note: str = Field(min_length=1, max_length=500)


class RevokeIn(BaseModel):
    jti: str = Field(pattern=r"^[a-f0-9]{12}$")


class Services:
    def __init__(self, clock=None):
        self.kms = KMSSim()
        self.kms.create_key("cmk-records")
        self.vault = Vault(self.kms, "cmk-records")
        self.tokens = TokenService("prototype-signing-key-change-me-32bytes!")
        self.service_keys = ServiceKeys()
        self.audit = AuditLog()
        self.limiter = RateLimiter(capacity=10, refill_per_s=1.0, **({"clock": clock} if clock else {}))


def create_app(svc: Services = None) -> FastAPI:
    svc = svc or Services()
    app = FastAPI(title="Secure records API", docs_url=None, redoc_url=None)
    app.state.svc = svc

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        resp = await call_next(request)
        resp.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["Content-Security-Policy"] = "default-src 'none'"
        return resp

    @app.exception_handler(Exception)
    async def generic_error(request: Request, exc: Exception):
        svc.audit.append("unknown", "unhandled_error", request.url.path, "error")
        return JSONResponse({"detail": "internal error"}, status_code=500)  # no stack trace to the caller

    def principal(request: Request):
        """Authenticate (token or service key) and apply the rate limit."""
        auth = request.headers.get("authorization", "")
        key = request.headers.get("x-api-key")
        who = None
        if auth.lower().startswith("bearer "):
            try:
                c = svc.tokens.verify(auth[7:])
                who = {"sub": c["sub"], "role": c["role"], "mfa": "mfa" in c.get("amr", []), "jti": c["jti"]}
            except jwt.PyJWTError as e:
                svc.audit.append("anonymous", "authenticate", request.url.path, "denied", reason=type(e).__name__)
                raise HTTPException(401, "invalid or expired credentials")
        elif key:
            rec = svc.service_keys.lookup(key)
            if not rec:
                svc.audit.append("anonymous", "authenticate", request.url.path, "denied", reason="bad_api_key")
                raise HTTPException(401, "invalid or expired credentials")
            who = {"sub": rec["key_id"], "role": rec["role"], "mfa": False, "jti": None}
        else:
            raise HTTPException(401, "authentication required")
        if not svc.limiter.allow(who["sub"]):
            svc.audit.append(who["sub"], "rate_limit", request.url.path, "denied")
            raise HTTPException(429, "too many requests")
        return who

    def need(role, mfa=False):
        def dep(request: Request, who=Depends(principal)):
            if ROLE_RANK[who["role"]] < ROLE_RANK[role]:
                svc.audit.append(who["sub"], "authorize", request.url.path, "denied", reason="role")
                raise HTTPException(403, "insufficient permissions")
            if mfa and not who["mfa"]:
                svc.audit.append(who["sub"], "authorize", request.url.path, "denied", reason="mfa_required")
                raise HTTPException(403, "multi-factor authentication required")
            return who
        return dep

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.post("/v1/records", status_code=201)
    def create_record(rec: RecordIn, who=Depends(need("analyst"))):
        svc.vault.put(rec.record_ref, rec.note)
        svc.audit.append(who["sub"], "create_record", rec.record_ref, "ok")
        return {"record_ref": rec.record_ref}

    @app.get("/v1/records/{ref}")
    def read_record(ref: str, who=Depends(need("viewer"))):
        if not re.match(REF_RE, ref) or ref not in svc.vault.rows:
            raise HTTPException(404, "not found")
        svc.audit.append(who["sub"], "read_record", ref, "ok")
        return {"record_ref": ref, "note": svc.vault.get(ref)}

    @app.post("/v1/admin/keys/rotate")
    def rotate(who=Depends(need("admin", mfa=True))):
        v = svc.kms.rotate("cmk-records")
        n = svc.vault.rewrap_all()
        svc.audit.append(who["sub"], "rotate_key", "cmk-records", "ok", version=v, rewrapped=n)
        return {"key_version": v, "data_keys_rewrapped": n}

    @app.post("/v1/admin/tokens/revoke")
    def revoke(body: RevokeIn, who=Depends(need("admin", mfa=True))):
        svc.tokens.revoke(body.jti)
        svc.audit.append(who["sub"], "revoke_token", body.jti, "ok")
        return {"revoked": body.jti}

    @app.get("/v1/admin/audit/verify")
    def verify_audit(who=Depends(need("admin", mfa=True))):
        ok, bad = svc.audit.verify()
        return {"intact": ok, "first_bad_entry": bad, "entries": len(svc.audit.entries)}

    return app
