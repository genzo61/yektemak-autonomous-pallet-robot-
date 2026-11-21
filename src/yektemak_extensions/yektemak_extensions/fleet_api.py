"""TOS/WMS benzetimi icin kucuk, surumlu REST API (v1, kimlik dogrulamasiz).

ERP entegrasyonu icin kimlik dogrulamali, senkron API v2'yi kullanin (fleet_manager surecinde,
varsayilan 127.0.0.1:8091; docs/PHASE6_ERP.md). v1 varsayilan olarak sadece yerel arayuze
baglanir; host:=0.0.0.0 yalnizca guvenilir agda kullanilmali."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
from urllib.parse import urlparse

import rclpy
from rclpy.node import Node
from std_msgs.msg import String


class FleetApi(Node):
    def __init__(self):
        super().__init__("fleet_api")
        self.declare_parameter("port", 8090)
        self.declare_parameter("host", "127.0.0.1")
        self.declare_parameter("cors_origins", "")     # virgulle ayrilmis; bos = CORS basligi yok
        origins = {o.strip() for o in self.get_parameter("cors_origins").value.split(",") if o.strip()}
        self.state, self.metrics = {}, {}
        self.lock = threading.Lock()
        self.command = self.create_publisher(String, "/fleet/command", 10)
        self.create_subscription(String, "/fleet/state", lambda m: self.cache("state", m.data), 10)
        self.create_subscription(String, "/fleet/metrics", lambda m: self.cache("metrics", m.data), 10)
        node = self

        class Handler(BaseHTTPRequestHandler):
            def send_json(self, code, payload):
                body = json.dumps(payload, ensure_ascii=False).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                origin = self.headers.get("Origin")
                if origin and origin in origins:
                    self.send_header("Access-Control-Allow-Origin", origin)
                    self.send_header("Vary", "Origin")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                path = urlparse(self.path).path
                with node.lock:
                    payload = node.state if path == "/api/v1/state" else node.metrics
                if path in ("/api/v1/state", "/api/v1/metrics"):
                    self.send_json(200, payload)
                elif path == "/healthz":
                    self.send_json(200, {"ok": True, "state_received": bool(node.state)})
                else:
                    self.send_json(404, {"error": "not_found"})

            def do_POST(self):
                path = urlparse(self.path).path
                try:
                    size = min(int(self.headers.get("Content-Length", "0")), 65536)
                    data = json.loads(self.rfile.read(size) or b"{}")
                except (ValueError, TypeError):
                    self.send_json(400, {"error": "invalid_json"})
                    return
                if path == "/api/v1/tasks":
                    cmd = {"cmd": "create_task", "pick": data.get("pick"), "drop": data.get("drop"),
                           "robot": data.get("robot", "auto")}
                elif path == "/api/v1/estop":
                    cmd = {"cmd": "estop", "robot": data.get("robot", "all"),
                           "on": bool(data.get("on", True))}
                elif path == "/api/v1/environment":
                    cmd = {"cmd": "environment", **data}
                else:
                    self.send_json(404, {"error": "not_found"})
                    return
                node.command.publish(String(data=json.dumps(cmd)))
                self.send_json(202, {"accepted": True, "command": cmd})

            def log_message(self, fmt, *args):
                node.get_logger().debug(fmt % args)

        host = self.get_parameter("host").value
        self.server = ThreadingHTTPServer((host, int(self.get_parameter("port").value)), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.get_logger().info(f"Filo REST API v1: http://{host}:{self.server.server_port}/api/v1/state "
                               "(kimlik dogrulamasiz; ERP icin API v2)")

    def cache(self, target, raw):
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            return
        with self.lock:
            setattr(self, target, data)

    def destroy_node(self):
        self.server.shutdown()
        self.server.server_close()
        super().destroy_node()


def main():
    rclpy.init()
    node = FleetApi()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    node.destroy_node()
    rclpy.try_shutdown()
