"""Uvicorn sunuculari: is parcaciginda (testler, gomulu kullanim) ya da CLI'den."""

from __future__ import annotations

import socket
import threading
import time
from typing import Any

import uvicorn

from movera_fleet.api.app import ApiContext, create_app
from movera_fleet.auth import ApiKeys, Sessions
from movera_fleet.fleet_service import FleetService


def uvicorn_config(app: Any, sock_or_host: Any, port: int = 0) -> uvicorn.Config:
    return uvicorn.Config(
        app,
        host=sock_or_host if isinstance(sock_or_host, str) else "127.0.0.1",
        port=port,
        log_level="warning",
        http="h11",
        server_header=False,
        date_header=True,
        access_log=False,
        lifespan="off",
        ws_ping_interval=20.0,
        ws_ping_timeout=20.0,
    )


class ThreadedServer:
    """Uvicorn'u arka plan is parcaciginda calistirir. Eski stdlib sunucusunun arayuzu:
    start(), stop(), server_address."""

    def __init__(self, app: Any, host: str = "127.0.0.1", port: int = 0):
        self.sock = socket.socket(socket.AF_INET6 if ":" in host else socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind((host, int(port)))
        self.server_address = self.sock.getsockname()
        self.server = uvicorn.Server(uvicorn_config(app, host, self.server_address[1]))
        self.app = app
        self._thread: threading.Thread | None = None

    def start(self, poll_interval: float | None = None) -> threading.Thread:
        self._thread = threading.Thread(
            target=self.server.run, kwargs={"sockets": [self.sock]}, name="api-v2", daemon=True
        )
        self._thread.start()
        deadline = time.time() + 10
        while not self.server.started and time.time() < deadline:
            time.sleep(0.01)
        return self._thread

    def server_close(self) -> None:
        self.sock.close()

    def stop(self) -> None:
        self.server.should_exit = True
        if self._thread:
            self._thread.join(timeout=5)
        self.sock.close()


def make_server(
    service: FleetService,
    keys: ApiKeys,
    host: str = "127.0.0.1",
    port: int = 8091,
    cors_origins: Any = (),
    log: Any = None,
    users: Any = None,
    sessions: Sessions | None = None,
    cookie_secure: bool = False,
    runtime: Any = None,
    bridge_token: str = "",
    panel_dir: str | None = None,
    license: Any = None,
) -> ThreadedServer:
    if len(keys) == 0 and not (users is not None and len(users) and sessions is not None):
        raise RuntimeError(
            "API v2 icin anahtar ya da panel kullanicisi yok: fleet/scripts/gen_api_key.py / "
            "fleet/scripts/add_user.py ile uretip ~/.config/movera/ altina ekleyin"
        )
    ctx = ApiContext(
        service=service,
        keys=keys,
        users=users,
        sessions=sessions,
        cors_origins=set(cors_origins or ()),
        cookie_secure=cookie_secure,
        log=log or (lambda text, level="info": None),
        runtime=runtime,
        bridge_token=bridge_token,
        license=license,
    )
    return ThreadedServer(create_app(ctx, panel_dir), host, port)
