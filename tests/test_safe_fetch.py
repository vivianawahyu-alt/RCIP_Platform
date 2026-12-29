"""Unduhan aman: server HTTPS lokal sungguhan (sertifikat uji), sambungan lewat IP yang dipaku."""
import datetime as dt
import ssl
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from app.corpus import safe_fetch
from app.corpus.safe_fetch import BlockedDownload, DownloadFailed

HOST = "portal.example.id"
PDF = b"%PDF-1.4 uji"
ROUTES = {  # path -> (status, header, isi)
    "/ok": (200, {"Content-Type": "application/pdf"}, PDF),
    "/hop": (302, {"Location": "/ok"}, b""),
    "/to-internal": (302, {"Location": "https://169.254.169.254/latest"}, b""),
    "/to-http": (302, {"Location": f"http://{HOST}/ok"}, b""),
    "/to-other": (302, {"Location": "https://lain.example.id/ok"}, b""),
    "/loop": (302, {"Location": "/loop"}, b""),
    "/missing": (404, {}, b""),
    "/error": (500, {}, b""),
    "/html": (200, {"Content-Type": "text/html"}, b"<html>"),
    "/gzip": (200, {"Content-Encoding": "gzip"}, b"x"),
    "/big": (200, {"Content-Type": "application/pdf"}, b"x" * 2048),
}
SEEN: list = []


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        SEEN.append((self.path, self.headers["Host"]))
        if self.path == "/slow":
            threading.Event().wait(1)
        status, headers, body = ROUTES.get(self.path, ROUTES["/ok"])
        try:
            self.send_response(status)
            for k, v in headers.items():
                self.send_header(k, v)
            if self.path != "/big":  # tanpa Content-Length: batas harus ditegakkan saat membaca
                self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except OSError:
            pass

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, HOST)])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - dt.timedelta(days=1))
            .not_valid_after(now + dt.timedelta(days=1))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(HOST)]), critical=False)
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .sign(key, hashes.SHA256()))
    folder = tmp_path_factory.mktemp("tls")
    (folder / "c.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    (folder / "k.pem").write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                     serialization.NoEncryption()))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(folder / "c.pem", folder / "k.pem")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    httpd.socket = context.wrap_socket(httpd.socket, server_side=True)
    httpd.handle_error = lambda *a: None
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd.server_address[1], str(folder / "c.pem")
    httpd.shutdown()


@pytest.fixture()
def get(server, monkeypatch):
    port, cafile = server
    SEEN.clear()
    monkeypatch.setattr(safe_fetch, "ALLOWED_PORTS", {port})
    monkeypatch.setattr(safe_fetch, "_resolve", lambda host, p: ["127.0.0.1"])  # hanya untuk server uji
    monkeypatch.setattr(safe_fetch, "_verify", lambda: ssl.create_default_context(cafile=cafile))

    def _get(path, host=HOST, allowed=lambda u: "lain." not in u, max_bytes=1024):
        return safe_fetch.download(f"https://{host}:{port}{path}", allowed, max_bytes)
    return _get


def test_pinned_ip_keeps_hostname_for_tls_and_host_header(get):
    assert get("/ok") == PDF
    assert SEEN[0][1].startswith(HOST + ":")


def test_certificate_for_other_hostname_is_rejected(get):
    with pytest.raises(DownloadFailed, match="ConnectError"):
        get("/ok", host="palsu.example.id")
    assert SEEN == []


def test_untrusted_certificate_is_rejected(get, monkeypatch):
    monkeypatch.setattr(safe_fetch, "_verify", lambda: True)
    with pytest.raises(DownloadFailed):
        get("/ok")
    assert SEEN == []


def test_safe_redirect_is_followed(get):
    assert get("/hop") == PDF


@pytest.mark.parametrize("path", ["/to-internal", "/to-http", "/to-other", "/loop", "/html", "/gzip", "/big"])
def test_dangerous_responses_are_blocked(get, path):
    with pytest.raises(BlockedDownload):
        get(path)


@pytest.mark.parametrize("path", ["/missing", "/error"])
def test_http_errors(get, path):
    with pytest.raises(DownloadFailed, match="HTTP"):
        get(path)


def test_declared_length_over_limit(get):
    with pytest.raises(BlockedDownload, match="MB"):
        get("/ok", max_bytes=3)


def test_timeout(get, monkeypatch):
    monkeypatch.setattr(safe_fetch, "TIMEOUT", safe_fetch.httpx.Timeout(0.2))
    with pytest.raises(DownloadFailed, match="batas waktu"):
        get("/slow")


@pytest.mark.parametrize("url", [
    "http://portal.example.id/a.pdf", "file:///etc/passwd", "ftp://portal.example.id/a", "https://",
    "https://user:pw@portal.example.id/a", "https://127.0.0.1/a", "https://[::1]/a", "https://2130706433/a",
    "https://127.1/a", "https://0x7f.0x1/a", "https://localhost/a", "https://db.internal/a",
    "https://portal.example.id:8443/a", "https://portal.example.id/x/../a", "https://portal.example.id/x/%2E%2e/a",
    "https://portal.example.id\\@127.0.0.1/a", "https://portal.example.id/a b",
])
def test_bad_urls_are_blocked_before_any_request(url):
    with pytest.raises(BlockedDownload):
        safe_fetch.download(url, lambda u: True, 100)


@pytest.mark.parametrize("address", ["127.0.0.1", "10.0.0.5", "172.16.1.1", "192.168.1.1", "169.254.169.254",
                                     "100.64.0.1", "0.0.0.0", "224.0.0.1", "::1", "fe80::1", "fc00::1",
                                     "::ffff:10.0.0.1", "2002:0a00:0001::1", "64:ff9b::a9fe:a9fe"])
def test_dns_to_internal_address_is_blocked(monkeypatch, address):
    answers = [(0, 0, 0, "", ("93.184.216.34", 443)), (0, 0, 0, "", (address, 443))]  # campur publik + internal
    monkeypatch.setattr(safe_fetch.socket, "getaddrinfo", lambda *a, **k: answers)
    with pytest.raises(BlockedDownload, match="non-publik"):
        safe_fetch.download("https://portal.example.id/a", lambda u: True, 100)


def test_url_outside_source_is_not_resolved(monkeypatch):
    monkeypatch.setattr(safe_fetch, "_resolve", lambda *a: pytest.fail("tidak boleh meresolusi"))
    with pytest.raises(BlockedDownload, match="di luar"):
        safe_fetch.download("https://portal.example.id/a", lambda u: False, 100)


def test_redact_removes_credentials_and_query():
    assert safe_fetch.redact("https://u:p@a.example.id/x?token=rahasia#f") == "https://a.example.id/x"
