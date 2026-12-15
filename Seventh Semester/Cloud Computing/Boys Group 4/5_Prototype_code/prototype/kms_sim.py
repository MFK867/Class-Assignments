"""Key-management stand-in (cloud KMS / Key Vault) with envelope encryption.

Master keys never leave the KMS object. Applications receive a data key plus a
wrapped (encrypted) copy; only the wrapped copy is stored next to the data.
Rotation adds a new key version; old versions stay so old data still decrypts.
Deleting the master key makes every wrapped data key, and so all data, unrecoverable.
"""
import json
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class KeyUnavailable(Exception):
    pass


class KMSSim:
    def __init__(self):
        self._keys = {}  # key_id -> {"versions": [bytes,...], "state": "Enabled"|"Deleted"}

    def create_key(self, key_id):
        self._keys[key_id] = {"versions": [AESGCM.generate_key(256)], "state": "Enabled"}
        return key_id

    def _live(self, key_id):
        k = self._keys.get(key_id)
        if not k or k["state"] != "Enabled":
            raise KeyUnavailable(f"key {key_id} is not available")
        return k

    def current_version(self, key_id):
        return len(self._live(key_id)["versions"])

    def rotate(self, key_id):
        k = self._live(key_id)
        k["versions"].append(AESGCM.generate_key(256))
        return len(k["versions"])

    def delete_key(self, key_id):
        self._keys[key_id]["state"] = "Deleted"
        self._keys[key_id]["versions"] = []

    def generate_data_key(self, key_id, context):
        k = self._live(key_id)
        version = len(k["versions"])
        dk = AESGCM.generate_key(256)
        return dk, self._wrap(k, version, dk, context)

    def decrypt_data_key(self, key_id, wrapped, context):
        k = self._live(key_id)
        version, blob = wrapped[0], wrapped[1:]
        nonce, ct = blob[:12], blob[12:]
        return AESGCM(k["versions"][version - 1]).decrypt(nonce, ct, json.dumps(context, sort_keys=True).encode())

    def rewrap(self, key_id, wrapped, context):
        """Re-encrypt a wrapped data key under the newest key version (data untouched)."""
        dk = self.decrypt_data_key(key_id, wrapped, context)
        k = self._live(key_id)
        return self._wrap(k, len(k["versions"]), dk, context)

    @staticmethod
    def _wrap(k, version, dk, context):
        nonce = os.urandom(12)
        ct = AESGCM(k["versions"][version - 1]).encrypt(nonce, dk, json.dumps(context, sort_keys=True).encode())
        return bytes([version]) + nonce + ct


class Vault:
    """Encrypts records at rest (AES-256-GCM, envelope encryption)."""

    def __init__(self, kms, key_id):
        self.kms, self.key_id, self.rows = kms, key_id, {}

    def put(self, ref, plaintext):
        ctx = {"record_ref": ref}
        dk, wrapped = self.kms.generate_data_key(self.key_id, ctx)
        nonce = os.urandom(12)
        ct = AESGCM(dk).encrypt(nonce, plaintext.encode(), json.dumps(ctx).encode())
        self.rows[ref] = {"wrapped_dk": wrapped, "nonce": nonce, "ct": ct}

    def get(self, ref):
        row = self.rows[ref]
        ctx = {"record_ref": ref}
        dk = self.kms.decrypt_data_key(self.key_id, row["wrapped_dk"], ctx)
        return AESGCM(dk).decrypt(row["nonce"], row["ct"], json.dumps(ctx).encode()).decode()

    def rewrap_all(self):
        for ref, row in self.rows.items():
            row["wrapped_dk"] = self.kms.rewrap(self.key_id, row["wrapped_dk"], {"record_ref": ref})
        return len(self.rows)
