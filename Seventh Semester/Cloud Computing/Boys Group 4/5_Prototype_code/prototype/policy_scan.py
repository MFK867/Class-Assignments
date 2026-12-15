"""Policy-as-code scanner for infrastructure definitions (a small stand-in for tools such as
Checkov, tfsec or cloud-native config rules). Reads a JSON resource inventory (the shape of a
parsed Terraform plan), applies the rules below and returns findings with severity.
Exit code 1 when a finding at or above --fail-on exists, so it can gate a CI pipeline."""
import argparse
import json
import sys

SEV = {"Critical": 4, "High": 3, "Medium": 2, "Low": 1}
ADMIN_PORTS = {22, 3389}
DB_PORTS = {5432, 3306, 1433}
WORLD = "0.0.0.0/0"


def _open_to_world(sg, ports):
    return [r for r in sg.get("ingress", []) if r.get("cidr") == WORLD and (r.get("port") in ports)]


RULES = [
    ("CS-001", "Storage bucket allows public access", "High", "storage_bucket",
     lambda p: not p.get("block_public_access", False)),
    ("CS-002", "Storage bucket not encrypted with a managed key", "High", "storage_bucket",
     lambda p: not p.get("kms_key")),
    ("CS-003", "Management port (SSH/RDP) open to the internet", "High", "security_group",
     lambda p: bool(_open_to_world(p, ADMIN_PORTS))),
    ("CS-004", "Database port open to the internet", "Critical", "security_group",
     lambda p: bool(_open_to_world(p, DB_PORTS))),
    ("CS-005", "Shared administrator account (no individual accountability)", "Critical", "iam_user",
     lambda p: p.get("admin", False) and p.get("shared", False)),
    ("CS-006", "Privileged identity without multi-factor authentication", "High", "iam_user",
     lambda p: p.get("admin", False) and not p.get("mfa", False)),
    ("CS-007", "IAM policy grants all actions on all resources", "High", "iam_policy",
     lambda p: any(s.get("action") == "*" and s.get("resource") == "*" for s in p.get("statements", []))),
    ("CS-008", "API listener accepts plaintext HTTP or TLS older than 1.2", "High", "listener",
     lambda p: (p.get("protocol") == "HTTP" and not p.get("redirect_to_https", False)) or
               (p.get("protocol") == "HTTPS" and p.get("min_tls", "1.0") < "1.2")),
    ("CS-009", "Audit logging disabled or not tamper-evident", "High", "audit_trail",
     lambda p: not (p.get("enabled") and p.get("multi_region") and p.get("log_validation"))),
    ("CS-010", "Database is public or not encrypted at rest", "High", "database",
     lambda p: p.get("publicly_accessible", False) or not p.get("encrypted", False)),
    ("CS-011", "Backups not isolated or not immutable", "High", "backup_vault",
     lambda p: p.get("shared_with_prod_credentials", False) or not (p.get("versioning") or p.get("object_lock"))),
    ("CS-012", "Secret stored in plain-text configuration", "High", "compute_instance",
     lambda p: any(k.lower().endswith(("password", "secret", "api_key", "token")) and not str(v).startswith("secretsmanager:")
                   for k, v in p.get("environment", {}).items())),
]


def scan(resources):
    findings = []
    for res in resources:
        for rid, title, sev, rtype, test in RULES:
            if res["type"] == rtype and test(res["properties"]):
                findings.append({"rule": rid, "severity": sev, "resource": f'{res["type"]}.{res["name"]}', "title": title})
    return sorted(findings, key=lambda f: (-SEV[f["severity"]], f["rule"], f["resource"]))


def summarize(findings):
    out = {s: 0 for s in SEV}
    for f in findings:
        out[f["severity"]] += 1
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("inventory")
    ap.add_argument("--fail-on", default="high", choices=["critical", "high", "medium", "low"])
    a = ap.parse_args()
    fs = scan(json.load(open(a.inventory)))
    for f in fs:
        print(f'{f["severity"]:8} {f["rule"]}  {f["resource"]:40} {f["title"]}')
    print("summary:", summarize(fs))
    sys.exit(1 if any(SEV[f["severity"]] >= SEV[a.fail_on.capitalize()] for f in fs) else 0)
