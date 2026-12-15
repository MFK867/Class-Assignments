"""Narration script for 'Secure by Design: A Cloud Security Blueprint in Action', and TTS rendering (Kokoro, open source)."""
import json
import os
import sys

SCENES = [
    ("title", "Secure by design: a cloud security blueprint in action. In the next few minutes, we follow one cloud application from its first design decision to a working test, and we look at what the protection costs."),
    ("problem", "Picture a university student portal. Twenty thousand users, a web front end, an application tier, and a database full of private records, all running in the cloud. Convenient, and exposed. A single public storage bucket, a single stolen password, or a single unencrypted connection can be enough for a breach. So where does security begin?"),
    ("shared", "It begins with a question: who is responsible? In the cloud, security is shared. The provider protects the data centres, the hardware, and the platform. The customer protects its data, its identities, and its configuration. The more you manage yourself, the more you own. Even in software as a service, the customer still controls users, roles and sharing. And our three goals never change: confidentiality, integrity, and availability."),
    ("identity", "Identity comes first, because a valid login can walk past every firewall. Every administrator gets an individual account, never a shared one. Multi-factor authentication adds a second proof, and phishing-resistant security keys are best for privileged users. Roles grant only the access a job needs. Applications get short-lived tokens, and their secrets live in a secrets manager, never in source code."),
    ("crypto", "Next, protect the data itself. At rest, records are encrypted with AES two fifty six, under keys held in a key management service, and rotated on a schedule. In transit, everything uses TLS one point three, and services inside the system prove their identity to each other with mutual TLS. But encryption is not magic. A compromised identity can still read decrypted data, and a deleted key means lost data. So encryption works alongside access control, never instead of it."),
    ("network", "Now the network. We split it into five zones: public, private application, data, management, and backup. Security groups follow one rule: default deny. Only four flows are allowed. The internet may reach the web tier on port four four three. The web tier may reach the application on eighty eighty. The application may reach the database on five four three two. And administrators, through a VPN, may reach one bastion host. Everything else is blocked, so a compromised web server still cannot talk to the database."),
    ("code", "Rules like these must not depend on someone remembering to click the right box. So the infrastructure is written as code, with Terraform, and every change travels through a pipeline with four automatic gates. First, a secret scan. Second, a policy scan of the configuration. Third, a scan of dependencies and images. Fourth, security tests. Then a named person approves, and only then does the change deploy."),
    ("threats", "Six threats cover most incidents. Misconfiguration, answered by automated scanning. Credential theft, answered by multi-factor authentication and least privilege. Insecure APIs, answered by validation and gateways. Data loss and ransomware, answered by encryption and isolated, tested backups. Denial of service, answered by a web application firewall and rate limits. And insider and supply chain risks, answered by audit trails, signed software and dependency scanning."),
    ("scan", "Does it work? We built a prototype, using only simulated resources. First we scanned a deliberately insecure stack. It had a public bucket, a database open to the internet, a shared administrator account, and a plain text listener. The scanner reported two critical and twelve high findings, and the pipeline gate failed. Then we scanned the hardened baseline. Zero findings. The gate passed."),
    ("tests", "Then we ran eight dry-run test cases. Administrators without multi-factor authentication were refused. Expired, altered and unsigned tokens were refused. A client limited to TLS one point two was refused. A client with no certificate was refused under mutual TLS. Bad input was rejected, and a burst of requests was rate limited. Stored data was unreadable without its key, and tampering was detected. All eight cases passed, fifty checks out of fifty."),
    ("timing", "Security also has a speed cost, so we measured it. A new plain connection took under two tenths of a millisecond. TLS one point three took about one and a quarter. Mutual TLS took about two and a quarter, because of the client certificate. Once a connection is reused, all three cost about nine hundredths of a millisecond. The full chain of application controls added about six tenths of a millisecond to a request. Strong security is cheap in time."),
    ("incident", "Now an incident drill. A service key is accidentally committed to a repository. The secret scanner finds it. Until the key is revoked, an attacker could use it. We revoke it, and the next request is refused. The audit log records the denial, contains no secret, and its hash chain is intact. When we edit or delete a log entry, the chain breaks, and the tampering is detected. Then we assess the data, restore a clean configuration, and add scanning so it cannot happen again."),
    ("cost", "Finally, cost. For a small portal, the servers, database and storage come to about two hundred eighty three dollars a month. The full blueprint adds about three hundred eighty five dollars of controls, for a total near six hundred sixty eight. An optimised version, with the same controls but smarter settings, adds about two hundred fifteen, a total near four ninety eight, a saving of twenty six percent. The prices are illustrative and must be verified before deployment. Some controls are never cut for cost: multi-factor authentication, encryption, default deny, audit logs, and isolated backups."),
    ("close", "So the blueprint is simple to say, and disciplined to build. Share responsibility clearly. Put identity first. Encrypt data at rest and in transit. Segment the network and deny by default. Build everything from reviewed code. Monitor, practise your response, and keep your evidence. That is cloud security, secure by design."),
]

if __name__ == "__main__":
    import soundfile as sf
    from kokoro_onnx import Kokoro

    k = Kokoro(os.environ.get("KOKORO_DIR", "/home/claude/tts") + "/kokoro-v1.0.onnx", os.environ.get("KOKORO_DIR", "/home/claude/tts") + "/voices-v1.0.bin")
    durations = {}
    only = sys.argv[1:]
    for name, text in SCENES:
        if only and name not in only:
            continue
        audio, sr = k.create(text, voice="af_heart", speed=1.0, lang="en-us")
        sf.write(os.environ.get("VIDEO_ROOT", "/home/claude/video") + f"/audio/{name}.wav", audio, sr)
        durations[name] = len(audio) / sr
        print(name, round(durations[name], 2), flush=True)
    if not only:
        json.dump(durations, open(os.environ.get("VIDEO_ROOT", "/home/claude/video") + "/audio/durations.json", "w"), indent=1)
