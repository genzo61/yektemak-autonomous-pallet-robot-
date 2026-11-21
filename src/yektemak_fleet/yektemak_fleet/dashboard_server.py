"""Operator panelini (derlenmis React uygulamasi) http ile sunar ve /api/ isteklerini filo
yoneticisinin REST API v2'sine aktarir (ayni koken: oturum cerezi HttpOnly + SameSite=Strict
calisir, CORS gerekmez).

  ros2 run yektemak_fleet dashboard_server   ->  http://localhost:8080

Parametreler: port (8080), host (0.0.0.0), api_url (http://127.0.0.1:8091).
"""

import functools
import http.server
import os
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

# Tarayici guvenlik basliklari. connect-src ws: rosbridge icin (canli durum, sadece okuma).
SECURITY_HEADERS = {
    "Content-Security-Policy": ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                                "img-src 'self' data:; connect-src 'self' ws: wss:; font-src 'self'; "
                                "frame-ancestors 'none'; base-uri 'self'; form-action 'self'"),
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}
FORWARD_REQ = ("Content-Type", "Cookie", "Authorization", "X-Requested-With", "Idempotency-Key", "Accept")
FORWARD_RESP = ("Content-Type", "Set-Cookie", "Location", "Idempotent-Replayed", "Retry-After",
                "WWW-Authenticate", "Allow", "Cache-Control")
MAX_BODY = 64 * 1024


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


class PanelHandler(http.server.SimpleHTTPRequestHandler):
    api_url = "http://127.0.0.1:8091"
    _opener = urllib.request.build_opener(_NoRedirect)

    def end_headers(self):
        for k, v in SECURITY_HEADERS.items():
            self.send_header(k, v)
        super().end_headers()

    # ------------------------------------------------------------------ API vekili
    def _proxy(self, method):
        try:
            size = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            size = 0
        if size > MAX_BODY:
            self.send_error(413)
            return
        body = self.rfile.read(size) if size else None
        headers = {k: self.headers[k] for k in FORWARD_REQ if self.headers.get(k)}
        headers["X-Forwarded-For"] = self.client_address[0]
        req = urllib.request.Request(self.api_url + self.path, data=body, headers=headers, method=method)
        try:
            resp = self._opener.open(req, timeout=10)
        except urllib.error.HTTPError as e:
            resp = e
        except (urllib.error.URLError, OSError):
            data = b'{"error": {"code": "API_UNAVAILABLE", "message": "filo yoneticisine ulasilamiyor"}}'
            self.send_response(502)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        data = resp.read()
        self.send_response(resp.status if hasattr(resp, "status") else resp.code)
        for k in FORWARD_RESP:
            for v in resp.headers.get_all(k) or []:
                self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):   # noqa: N802
        if self.path.startswith("/api/") or self.path == "/healthz":
            return self._proxy("GET")
        return super().do_GET()

    def do_HEAD(self):   # noqa: N802
        return super().do_HEAD()

    def do_POST(self):   # noqa: N802
        if self.path.startswith("/api/"):
            return self._proxy("POST")
        self.send_error(405)

    def do_DELETE(self):   # noqa: N802
        if self.path.startswith("/api/"):
            return self._proxy("DELETE")
        self.send_error(405)

    def log_message(self, fmt, *args):
        pass


def make_server(root, host="0.0.0.0", port=8080, api_url="http://127.0.0.1:8091"):
    handler = type("Handler", (PanelHandler,), {"api_url": api_url.rstrip("/")})
    ThreadingHTTPServer.allow_reuse_address = True
    srv = ThreadingHTTPServer((host, port), functools.partial(handler, directory=root))
    srv.daemon_threads = True
    return srv


def main():
    import rclpy
    from ament_index_python.packages import get_package_share_directory

    rclpy.init()
    node = rclpy.create_node("dashboard_server")
    port = node.declare_parameter("port", 8080).value
    host = node.declare_parameter("host", "0.0.0.0").value
    api_url = node.declare_parameter("api_url", "http://127.0.0.1:8091").value
    root = os.path.join(get_package_share_directory("yektemak_fleet"), "web")
    srv = make_server(root, host, port, api_url)
    node.get_logger().info(f"Operator paneli: http://localhost:{port}  (API: {api_url}, klasor: {root})")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    srv.server_close()
    rclpy.try_shutdown()


if __name__ == "__main__":
    main()
