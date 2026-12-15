"""Authentication and authorization helpers.

Production would validate OIDC tokens (RS256/ES256 via the identity provider's JWKS);
the prototype signs HS256 tokens locally so the checks can be run offline."""
import hashlib
import time
import uuid

import jwt

ISSUER, AUDIENCE = "campus-idp.example", "secure-portal-api"
ROLE_RANK = {"viewer": 1, "analyst": 2, "admin": 3}


class TokenService:
    def __init__(self, signing_key):
        self.key, self.revoked = signing_key, set()

    def issue(self, sub, role, mfa=False, ttl=900, now=None):
        now = int(now if now is not None else time.time())
        claims = {"iss": ISSUER, "aud": AUDIENCE, "sub": sub, "role": role,
                  "amr": ["pwd", "mfa"] if mfa else ["pwd"],
                  "iat": now, "exp": now + ttl, "jti": uuid.uuid4().hex[:12]}
        return jwt.encode(claims, self.key, algorithm="HS256")

    def verify(self, token):
        """Raises jwt.PyJWTError on any problem. Only HS256 is accepted ('none' is refused)."""
        claims = jwt.decode(token, self.key, algorithms=["HS256"], audience=AUDIENCE, issuer=ISSUER,
                            options={"require": ["exp", "iat", "sub", "jti"]})
        if claims["jti"] in self.revoked:
            raise jwt.InvalidTokenError("token revoked")
        return claims

    def revoke(self, jti):
        self.revoked.add(jti)


class ServiceKeys:
    """Service API keys: only SHA-256 hashes are stored, so a database leak does not leak keys."""

    def __init__(self):
        self.keys = {}

    @staticmethod
    def _h(raw):
        return hashlib.sha256(raw.encode()).hexdigest()

    def register(self, key_id, raw_key, role="analyst"):
        self.keys[self._h(raw_key)] = {"key_id": key_id, "role": role, "active": True}

    def lookup(self, raw_key):
        rec = self.keys.get(self._h(raw_key))
        return rec if rec and rec["active"] else None

    def revoke(self, key_id):
        for rec in self.keys.values():
            if rec["key_id"] == key_id:
                rec["active"] = False
                return True
        return False


class RateLimiter:
    """Token bucket per caller; `clock` is injectable so tests are deterministic."""

    def __init__(self, capacity=10, refill_per_s=1.0, clock=time.monotonic):
        self.capacity, self.rate, self.clock, self.state = capacity, refill_per_s, clock, {}

    def allow(self, caller):
        now = self.clock()
        tokens, last = self.state.get(caller, (self.capacity, now))
        tokens = min(self.capacity, tokens + (now - last) * self.rate)
        if tokens >= 1:
            self.state[caller] = (tokens - 1, now)
            return True
        self.state[caller] = (tokens, now)
        return False
