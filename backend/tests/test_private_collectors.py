"""Loopback mTLS exercise with ephemeral identities and no external destination."""

import os
import shutil
import ssl
import subprocess
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from urllib.request import urlopen

import pytest

from frontend.public import sentinel_collector, sentinel_connect, sentinel_outbox


@pytest.mark.skipif(not shutil.which("openssl"), reason="requires openssl")
def test_private_delivery(tmp_path, monkeypatch):
    for name in ("client", "server"):
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-days",
                "1",
                "-subj",
                "/CN=" + name,
                "-addext",
                "subjectAltName=IP:127.0.0.1",
                "-out",
                name + ".crt",
                "-keyout",
                name + ".key",
            ],
            cwd=tmp_path,
            check=True,
            capture_output=True,
        )
    observed = []

    class Receiver(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            observed.append(
                (
                    self.path,
                    self.headers["Authorization"],
                    self.connection.getpeercert()["subject"],
                )
            )
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"accepted":1,"duplicates":0}')

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(tmp_path / "server.crt", tmp_path / "server.key")
    context.load_verify_locations(tmp_path / "client.crt")
    context.verify_mode = ssl.CERT_REQUIRED
    key = tmp_path / "client.key"
    key.chmod(0o600)
    monkeypatch.setenv("SENTINEL_CLIENT_KEY", str(key))
    monkeypatch.setenv("SENTINEL_CLIENT_CERT", str(tmp_path / "client.crt"))
    monkeypatch.setenv("SENTINEL_SERVER_CA", str(tmp_path / "server.crt"))
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    with HTTPServer(("127.0.0.1", 0), Receiver) as server:
        server.socket = context.wrap_socket(server.socket, server_side=True)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"https://127.0.0.1:{server.server_port}/api/ingest"
            monkeypatch.setenv("SENTINEL_INGEST", url)
            monkeypatch.setenv("SENTINEL_KEY", "sai_test")
            server_only = ssl.create_default_context(cafile=tmp_path / "server.crt")
            with pytest.raises(OSError):
                urlopen(url, data=b"{}", context=server_only, timeout=3)
            assert observed == []
            sentinel_collector.send(url, "sai_test", {"cpu_pct": 1})
            sentinel_connect.push({"events": [{}]})
            assert len(observed) == 2
            for path, auth, peer in observed:
                assert (path, auth) == ("/api/ingest", "Bearer sai_test")
                assert peer[0][0] == ("commonName", "client")
            if os.name == "posix":
                key.chmod(0o644)
                with pytest.raises(SystemExit):
                    sentinel_outbox.private_client(url, sentinel_connect.NoRedirect)
        finally:
            server.shutdown()
            thread.join(timeout=5)


def test_refuse_partial_client_settings(monkeypatch):
    monkeypatch.delenv("SENTINEL_CLIENT_KEY", raising=False)
    monkeypatch.setenv("SENTINEL_CLIENT_CERT", "test")
    with pytest.raises(SystemExit, match="certificate"):
        sentinel_collector.send("https://example.org/api/ingest", "test", {})
    with pytest.raises(SystemExit, match="HTTPS"):
        sentinel_collector.send("http://localhost/api/ingest", "test", {})
