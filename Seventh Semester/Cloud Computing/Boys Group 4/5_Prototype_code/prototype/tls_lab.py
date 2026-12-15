"""Local TLS 1.3 / mutual-TLS lab: private CA, server and client certificates, tiny HTTPS servers."""
import datetime as dt
import http.client
import http.server
import ssl
import tempfile
import threading
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


def _name(cn):
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])


def _write(path, obj, key=False):
    if key:
        data = obj.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    else:
        data = obj.public_bytes(serialization.Encoding.PEM)
    Path(path).write_bytes(data)


def make_pki(directory, names=("ca", "server", "client", "rogue-ca", "rogue-client")):
    """Creates a CA with a server cert (localhost) and client cert, plus an untrusted rogue CA and client."""
    d = Path(directory)
    now = dt.datetime.now(dt.timezone.utc)

    def make_ca(cn):
        key = ec.generate_private_key(ec.SECP256R1())
        cert = (x509.CertificateBuilder().subject_name(_name(cn)).issuer_name(_name(cn)).public_key(key.public_key())
                .serial_number(x509.random_serial_number()).not_valid_before(now - dt.timedelta(minutes=5))
                .not_valid_after(now + dt.timedelta(days=30))
                .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
                .sign(key, hashes.SHA256()))
        return key, cert

    def make_leaf(cn, ca_key, ca_cert, server):
        key = ec.generate_private_key(ec.SECP256R1())
        b = (x509.CertificateBuilder().subject_name(_name(cn)).issuer_name(ca_cert.subject).public_key(key.public_key())
             .serial_number(x509.random_serial_number()).not_valid_before(now - dt.timedelta(minutes=5))
             .not_valid_after(now + dt.timedelta(days=7))
             .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH if server else ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False))
        if server:
            b = b.add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False)
        return key, b.sign(ca_key, hashes.SHA256())

    ca_key, ca_cert = make_ca("Lab Root CA")
    rg_key, rg_cert = make_ca("Rogue CA")
    sk, sc = make_leaf("localhost", ca_key, ca_cert, True)
    ck, cc = make_leaf("service-a", ca_key, ca_cert, False)
    rk, rc = make_leaf("attacker", rg_key, rg_cert, False)
    for n, o, k in [("ca.pem", ca_cert, False), ("server.pem", sc, False), ("server.key", sk, True),
                    ("client.pem", cc, False), ("client.key", ck, True), ("rogue-ca.pem", rg_cert, False),
                    ("rogue-client.pem", rc, False), ("rogue-client.key", rk, True)]:
        _write(d / n, o, key=k)
    return d


class _Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True  # without this, headers and body in separate packets add a ~40 ms delayed-ACK stall

    def do_GET(self):
        body = b'{"status":"ok"}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def start_server(pki, mode):
    """mode: 'plain' | 'tls' (TLS 1.3 only) | 'mtls' (TLS 1.3 + client certificate required)."""
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    if mode != "plain":
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_3
        ctx.load_cert_chain(pki / "server.pem", pki / "server.key")
        if mode == "mtls":
            ctx.verify_mode = ssl.CERT_REQUIRED
            ctx.load_verify_locations(pki / "ca.pem")
        srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.server_address[1]


def client_ctx(pki, trust="ca.pem", cert=None, max_version=None):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = True
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.load_verify_locations(pki / trust)
    if cert:
        ctx.load_cert_chain(pki / f"{cert}.pem", pki / f"{cert}.key")
    if max_version:
        ctx.maximum_version = max_version
    return ctx


def get(port, ctx=None, conn=None):
    """One GET; returns (status, negotiated_tls_version or None)."""
    c = conn or (http.client.HTTPSConnection("localhost", port, context=ctx, timeout=5) if ctx
                 else http.client.HTTPConnection("127.0.0.1", port, timeout=5))
    c.request("GET", "/")
    r = c.getresponse()
    r.read()
    ver = c.sock.version() if hasattr(c.sock, "version") else None
    if conn is None:
        c.close()
    return r.status, ver


def tmp_pki():
    return make_pki(tempfile.mkdtemp(prefix="pki_"))
