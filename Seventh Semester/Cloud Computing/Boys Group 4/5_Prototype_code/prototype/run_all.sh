#!/usr/bin/env bash
# Runs the whole prototype: scans, eight dry-run tests, overhead benchmark, charts. About 30 seconds, CPU only.
set -e
cd "$(dirname "$0")"
pip install -q -r requirements.txt
echo "== 1. Policy-as-code scan (insecure stack: expected to FAIL the gate) =="
python policy_scan.py infra/insecure_stack.json || echo "(gate failed as expected)"
echo "== 2. Policy-as-code scan (hardened baseline: expected to pass) =="
python policy_scan.py infra/secure_stack.json
echo "== 3. Secret scan: before and after remediation =="
python secret_scan.py sample_repo/before || echo "(secrets found as expected)"
python secret_scan.py sample_repo/after
echo "== 4. Eight dry-run security test cases =="
python dry_run_tests.py
echo "== 5. Overhead benchmark =="
python benchmark.py
echo "== 6. Charts =="
python plot_results.py
