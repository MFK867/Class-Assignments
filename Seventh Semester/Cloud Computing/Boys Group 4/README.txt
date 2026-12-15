CLOUD SECURITY ARCHITECTURE BLUEPRINT: COMPLEX COMPUTING PROBLEM (CCP) SUBMISSION
Group: Muhammad Ahmad Mustafa, Huzaifa Rizwan, Javed Mehmood, Masood Bakhtiar
Department of Computer Science, The University of Faisalabad. Prepared 11 December 2026.
(Structure follows the Boys_Group_7 sample package.)

FOLDERS
1_Report/            Report (DOCX and PDF, 18 pages): fundamentals, shared responsibility, IAM, encryption,
                     network security, IaC pipeline, threats, monitoring and incident response, reference
                     architecture, risk register and 12-control checklist, prototype results, cost
                     estimation, governance, course review with scenario questions, references.
2_Presentation/      Your 34-slide deck with speaker notes added to every slide (PPTX and PDF).
                     Slides themselves are unchanged.
3_Cost_worksheet/    Cost_estimation_worksheet.xlsx: blue cells are inputs, everything else is a live formula.
                     Three scenarios: reference baseline, full blueprint, cost-optimised blueprint.
4_Documentary_video/ Secure_by_Design_Cloud_Security_in_Action.mp4 (6 min 38 s, 1080p, narrated) and .srt subtitles.
5_Prototype_code/
   prototype/        Runnable prototype. `bash run_all.sh` (about 10 s, CPU only, Python 3):
                       policy_scan.py   policy-as-code scanner, 12 rules, CI gate exit code
                       secret_scan.py   secret scanner (masked output)
                       secure_api.py    FastAPI: tokens/service keys, roles, MFA for admins, validation,
                                        rate limit, envelope encryption, hash-chained audit log
                       kms_sim.py, audit_log.py, auth.py, nsg_sim.py, tls_lab.py (TLS 1.3 and mutual TLS lab)
                       dry_run_tests.py eight dry-run security test cases -> results/dry_run_results.json
                       benchmark.py     cost in time of TLS, mTLS and the control chain
                       infra/           insecure and hardened inventories; main.tf (illustrative, not applied)
                       Dockerfile, security_pipeline.yaml, requirements.txt
   video_source/     narration.py (script + Kokoro text-to-speech), render.py (pycairo + ffmpeg scenes)

RESULTS (from results/*.json)
  Dry-run tests: 8 of 8 cases passed, 50 of 50 checks.
  Scan: insecure stack 2 Critical + 12 High findings; hardened baseline 0.
  New-connection latency p50 (loopback): plain 0.17 ms, TLS 1.3 1.25 ms, mutual TLS 2.25 ms; reused connection about 0.09 ms.
  Cost (illustrative, per month): reference $285.61, full blueprint $668.25, optimised $497.70 (26% lower than full).

HONEST LIMITS
  - Everything is simulated locally; no cloud account or billable resource was used.
  - main.tf was not applied or validated (Terraform was not installed).
  - Prices: KMS, Secrets Manager and WAF were checked on AWS pages in December 2026 (WAF pricing model changes
    1 Feb 2027); all other rates are approximate. Verify in the AWS Pricing Calculator.
  - Placeholders to fill in the report cover: group name, course code, instructor name.
  - Timings vary slightly between runs and machines.

REBUILDING THE VIDEO
  pip install kokoro-onnx soundfile pycairo numpy; download kokoro-v1.0.onnx and voices-v1.0.bin into a folder,
  set KOKORO_DIR to it, then: python narration.py && python render.py all   (needs ffmpeg and the Inter font).
