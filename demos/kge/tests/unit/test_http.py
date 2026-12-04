"""The shared web transport refuses local and non-web resources before opening them."""
import gzip
import ssl
import threading
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.client import IncompleteRead, RemoteDisconnected
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from kge.adapters import http


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://example.com/data", "data:text/plain,private", "/local/file", "//example.com/file"])
@pytest.mark.parametrize("as_request", [False, True])
def test_non_http_scheme_is_refused_before_transport(monkeypatch, url, as_request):
    def unexpected(*handlers):
        pytest.fail("a refused URL reached the transport")

    monkeypatch.setattr(urllib.request, "build_opener", unexpected)
    request = urllib.request.Request(url) if as_request and ":" in url else url
    with pytest.raises(urllib.error.URLError, match="only http and https"):
        http.open_http(request, timeout=7)


@pytest.mark.parametrize("scheme", ["http", "https", "HTTPS"])
@pytest.mark.parametrize("as_request", [False, True])
def test_web_transport_preserves_request_and_timeout(monkeypatch, scheme, as_request):
    url = f"{scheme}://example.com/api"
    request = urllib.request.Request(url, data=b'{}', headers={"Content-Type": "application/json"}, method="POST") if as_request else url
    calls, response = [], object()

    def opened(value, *, timeout):
        calls.append((value, timeout))
        return response

    monkeypatch.setattr(urllib.request, "build_opener", lambda *handlers: SimpleNamespace(open=opened))
    assert http.open_http(request, timeout=7) is response
    assert calls == [(request, 7)]


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://example.com/data", "data:text/plain,private"])
def test_redirect_to_non_web_scheme_is_refused_without_network(url):
    class Redirect(urllib.request.HTTPHandler):
        def http_open(self, request):
            return self.parent.error("http", request, SimpleNamespace(close=lambda: None), 302, "Found", {"location": url})

    with pytest.MonkeyPatch.context() as mp:
        build = urllib.request.build_opener
        mp.setattr(urllib.request, "build_opener", lambda *handlers: build(Redirect(), *handlers))
        with pytest.raises(urllib.error.URLError):
            http.open_http("http://example.com/start", timeout=7)


@contextmanager
def cloud_server():
    class Server(ThreadingHTTPServer):
        accepted = 0

        def get_request(self):
            sock, addr = super().get_request()
            self.accepted += 1
            return sock, addr

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self):
            self.server.calls.append((self.path, self.headers.get("Authorization")))
            body = self.server.body
            if self.path == "/together":
                self.server.together.wait(timeout=5)
            if self.path == "/redirect":
                self.send_response(302)
                self.send_header("Location", self.server.redirect)
            elif self.path == "/error":
                self.send_response(403)
            else:
                self.send_response(200)
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(body) + (1 if self.path == "/short" else 0)))
            self.end_headers()
            self.wfile.write(body)
            if self.path == "/short":
                self.close_connection = True

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self.server.calls.append((self.path, self.headers.get("Authorization")))
            self.close_connection = True

        def log_message(self, *args):
            pass

    with Server(("127.0.0.1", 0), Handler) as server:
        server.url = f"http://127.0.0.1:{server.server_port}"
        server.body = gzip.compress(b"cloud object")
        server.calls = []
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


def test_cloud_reads_reuse_sockets_and_keep_raw_bytes_credentials_and_http_errors(monkeypatch):
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    with cloud_server() as server:
        for token in ("first", "second"):
            req = http.CloudRequest(server.url, headers={"Authorization": token})
            with http.open_http(req, timeout=5) as response:
                assert response.status == 200 and response.read() == server.body
        with pytest.raises(urllib.error.HTTPError) as denied:
            http.open_http(http.CloudRequest(server.url + "/error"), timeout=5)
        assert denied.value.code == 403 and denied.value.read() == server.body
        denied.value.close()
        with http.open_http(http.CloudRequest(server.url), timeout=5) as response:
            assert response.read() == server.body
        assert server.calls == [("/", "first"), ("/", "second"), ("/error", None), ("/", None)]
        assert server.accepted == 1
        with http.open_http(server.url, timeout=5) as response:
            assert response.read() == server.body
        assert server.accepted == 2


def test_cloud_partial_body_closes_connection_and_ambiguous_write_is_sent_once(monkeypatch):
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    with cloud_server() as server:
        with http.open_http(http.CloudRequest(server.url), timeout=5) as response:
            assert response.read(1) == server.body[:1]
        with http.open_http(http.CloudRequest(server.url), timeout=5) as response:
            assert response.read() == server.body
        with pytest.raises(RemoteDisconnected):
            http.open_http(http.CloudRequest(server.url, data=b"one write"), timeout=5)
        assert server.accepted == 2 and len(server.calls) == 3
        with http.open_http(http.CloudRequest(server.url + "/short"), timeout=5) as response:
            with pytest.raises(IncompleteRead):
                response.read()
        with http.open_http(http.CloudRequest(server.url), timeout=5) as response:
            assert response.read() == server.body
        assert server.accepted == 4


def test_cloud_concurrent_calls_reuse_independent_connections(monkeypatch):
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    with cloud_server() as server:
        server.together = threading.Barrier(4)

        def read(_):
            with http.open_http(http.CloudRequest(server.url + "/together"), timeout=5) as response:
                return response.read()

        with ThreadPoolExecutor(max_workers=4) as executor:
            for _ in range(3):
                assert list(executor.map(read, range(4))) == [server.body] * 4
        assert server.accepted == 4 and len(server.calls) == 12


def test_cloud_redirects_use_the_destination_origin_and_trace_policy(monkeypatch):
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    with cloud_server() as first, cloud_server() as second:
        first.redirect = second.url + "/target"
        monkeypatch.setattr(http, "trace_headers", lambda url: {"Traceparent": "listed"} if url.startswith(first.url) else {})
        sent = []
        traced = http.CloudConnections.http_open

        def record(handler, req):
            sent.append((req.full_url, req.get_header("Traceparent")))
            return traced(handler, req)
        monkeypatch.setattr(http.CloudConnections, "http_open", record)
        with http.open_http(http.CloudRequest(first.url + "/redirect"), timeout=5) as response:
            assert response.read() == second.body
        assert sent == [(first.url + "/redirect", "listed"), (second.url + "/target", None)]
        assert first.accepted == second.accepted == 1
        first.redirect = "file:///private"
        with pytest.raises(urllib.error.HTTPError):
            http.open_http(http.CloudRequest(first.url + "/redirect"), timeout=5)


@pytest.mark.parametrize("scheme", ["http", "https"])
def test_cloud_proxy_is_handled_by_urllib_before_any_direct_connection(monkeypatch, scheme):
    monkeypatch.setattr(urllib.request, "getproxies", lambda: {scheme: "http://proxy.example:8765"})
    monkeypatch.setattr(urllib.request, "proxy_bypass", lambda host: False)
    monkeypatch.setattr("kge.adapters.http._connection", lambda *args: pytest.fail("opened a direct socket"))
    reached = []

    def proxy(handler, req):
        reached.append((req.host, req.selector, req._tunnel_host, req.timeout))
        return SimpleNamespace(code=200, msg="OK", info=dict)
    handler = urllib.request.HTTPHandler if scheme == "http" else urllib.request.HTTPSHandler
    monkeypatch.setattr(handler, scheme + "_open", proxy)
    url = f"{scheme}://cloud.example/media"
    http.open_http(http.CloudRequest(url), timeout=7)
    expected = (url, None) if scheme == "http" else ("/media", "cloud.example")
    assert reached == [("proxy.example:8765", *expected, 7)]


def test_cloud_tls_verifies_the_host_and_certificate_with_the_standard_context():
    conn = http._connection(("https", "cloud.example"), timeout=7)
    try:
        assert conn.sock is None and conn.timeout == 7
        assert conn._context.check_hostname and conn._context.verify_mode == ssl.CERT_REQUIRED
    finally:
        conn.close()
