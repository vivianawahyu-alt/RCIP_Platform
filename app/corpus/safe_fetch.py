"""Unduhan aman untuk autofetch (pencegahan SSRF).

Setiap hop (URL awal dan tiap redirect): URL diperiksa -> aturan sumber (`allowed`) -> DNS diresolusi sekali,
SEMUA alamat harus publik -> koneksi ditujukan ke IP hasil pemeriksaan itu (tidak meresolusi ulang, jadi DNS
rebinding tidak berpengaruh). Header Host, SNI, dan verifikasi sertifikat TLS tetap memakai nama host asli."""
import ipaddress
import socket
import time
from typing import Callable
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpx

from app.corpus.sources import has_dot_segments, host_problem

ALLOWED_PORTS = {443}
MAX_REDIRECTS = 5
TIMEOUT = httpx.Timeout(30, connect=10)
TOTAL_SECONDS = 180  # batas keseluruhan, agar server yang mengirim sangat lambat tidak menahan job
ALLOWED_TYPES = {"", "application/pdf", "application/x-pdf", "application/octet-stream", "binary/octet-stream"}
_NAT64 = ipaddress.ip_network("64:ff9b::/96")


class BlockedDownload(ValueError):
    """Ditolak oleh aturan keamanan (URL, alamat tujuan, redirect, tipe, atau ukuran)."""


class DownloadFailed(RuntimeError):
    """Gangguan teknis (DNS, koneksi, TLS, timeout, status HTTP)."""


def redact(url: str) -> str:
    """URL untuk log/audit: tanpa kredensial, query, dan fragmen."""
    try:
        p = urlsplit(str(url))
        return urlunsplit((p.scheme, p.netloc.rsplit("@", 1)[-1], p.path, "", ""))[:500]
    except ValueError:
        return "(URL tidak terbaca)"


def _is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%")[0])
    if ip.version == 6:  # alamat IPv4 yang dibungkus IPv6 dinilai dari IPv4-nya
        inner = ip.ipv4_mapped or ip.sixtofour
        if inner is None and ip in _NAT64:
            inner = ipaddress.ip_address(int(ip) & 0xFFFFFFFF)
        ip = inner or ip
    return ip.is_global and not ip.is_multicast


def _resolve(host: str, port: int) -> list[str]:
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise DownloadFailed(f"nama host tidak dapat diresolusi: {host}") from None
    addresses = list(dict.fromkeys(i[4][0] for i in infos))
    if not addresses or not all(_is_public(a) for a in addresses):
        raise BlockedDownload(f"host {host} mengarah ke alamat internal/non-publik")
    return addresses


def _verify():
    return True  # verifikasi sertifikat bawaan httpx; jangan pernah diganti False


def _check_url(url: str) -> tuple[str, int]:
    if any(ord(c) <= 32 or ord(c) == 127 or c == "\\" for c in url):
        raise BlockedDownload("URL memuat spasi, karakter kontrol, atau garis miring terbalik")
    try:
        p = urlsplit(url)
        port = p.port or 443
    except ValueError:
        raise BlockedDownload("URL tidak valid") from None
    if p.scheme != "https":
        raise BlockedDownload("hanya URL https yang boleh diunduh")
    if p.username is not None or p.password is not None:
        raise BlockedDownload("URL tidak boleh memuat kredensial")
    host = p.hostname or ""
    if (problem := host_problem(host)):
        raise BlockedDownload(problem)
    if port not in ALLOWED_PORTS:
        raise BlockedDownload(f"port {port} tidak diizinkan")
    if has_dot_segments(p.path):
        raise BlockedDownload("path URL tidak boleh memuat segmen '.' atau '..'")
    return host, port


def _request(client: httpx.Client, url: str, host: str, address: str) -> httpx.Response:
    target = httpx.URL(url)
    netloc = target.netloc.decode("ascii")
    request = client.build_request("GET", target.copy_with(host=address), headers={"Host": netloc})
    request.extensions = {**request.extensions, "sni_hostname": target.raw_host.decode("ascii")}
    return client.send(request, stream=True)


def _read(response: httpx.Response, max_bytes: int, deadline: float) -> bytes:
    content_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
    if content_type not in ALLOWED_TYPES:
        raise BlockedDownload(f"tipe berkas tidak diizinkan: {content_type[:80]}")
    if response.headers.get("content-encoding", "identity").lower() != "identity":
        raise BlockedDownload("respons terkompresi tidak diterima")
    too_big = f"berkas lebih dari {max_bytes // (1024 * 1024)} MB"
    length = response.headers.get("content-length", "")
    if length.isdigit() and int(length) > max_bytes:
        raise BlockedDownload(too_big)
    data = bytearray()
    for chunk in response.iter_raw():
        data += chunk
        if len(data) > max_bytes:
            raise BlockedDownload(too_big)
        if time.monotonic() > deadline:
            raise DownloadFailed("unduhan melebihi batas waktu")
    return bytes(data)


def download(url: str, allowed: Callable[[str], bool], max_bytes: int) -> bytes:
    deadline = time.monotonic() + TOTAL_SECONDS
    for hop in range(MAX_REDIRECTS + 1):
        host, port = _check_url(url)
        if not allowed(url):
            raise BlockedDownload(("redirect" if hop else "download_url") + " di luar daftar URL sumber yang diizinkan")
        addresses = _resolve(host, port)
        # client baru per hop: koneksi ke IP yang sama tidak dipakai ulang untuk nama host lain.
        # trust_env=False: variabel proxy tidak boleh mengalihkan tujuan koneksi.
        with httpx.Client(timeout=TIMEOUT, follow_redirects=False, trust_env=False, verify=_verify(),
                          headers={"User-Agent": "RCIP-capstone/1.0", "Accept-Encoding": "identity"}) as client:
            try:
                for i, address in enumerate(addresses):
                    try:
                        response = _request(client, url, host, address)
                        break
                    except httpx.ConnectError:
                        if i == len(addresses) - 1:
                            raise
                try:
                    if response.status_code in (301, 302, 303, 307, 308):
                        location = response.headers.get("location")
                        if not location:
                            raise DownloadFailed("redirect tanpa header Location")
                        url = urljoin(url, location)
                        continue
                    if response.status_code != 200:
                        raise DownloadFailed(f"server menjawab HTTP {response.status_code}")
                    return _read(response, max_bytes, deadline)
                finally:
                    response.close()
            except httpx.TimeoutException:
                raise DownloadFailed("unduhan melebihi batas waktu") from None
            except (httpx.HTTPError, httpx.InvalidURL) as e:
                # pesan asli httpx dapat memuat URL lengkap, jadi hanya jenis galatnya yang diteruskan
                raise DownloadFailed(f"koneksi gagal ({type(e).__name__})") from None
    raise BlockedDownload(f"lebih dari {MAX_REDIRECTS} redirect")
