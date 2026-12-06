"""`movera-fleet`: filo backend'ini calistirir.

  movera-fleet --config fleet.yaml [--stations ...] [--panel-dir web/dist --panel-port 8080]

API: http://<api_host>:<api_port>/api/v2 (varsayilan 127.0.0.1:8091). `--panel-port` verilirse ayni
uygulama ikinci bir dinleyicide (varsayilan 0.0.0.0) panel ile birlikte sunulur.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import signal

import uvicorn

from movera_fleet.api.app import ApiContext, create_app
from movera_fleet.api.server import uvicorn_config
from movera_fleet.runtime import FleetRuntime
from movera_fleet.settings import FleetSettings

log = logging.getLogger("movera_fleet")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        prog="movera-fleet", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--config", help="Ayar dosyasi (YAML; eski fleet_manager ros__parameters bicimi de olur)")
    ap.add_argument("--stations", dest="stations_file")
    ap.add_argument("--erp-locations", dest="erp_locations_file")
    ap.add_argument("--db", dest="db_path")
    ap.add_argument("--fresh-db", dest="fresh_db", action="store_true", default=None)
    ap.add_argument("--mode", choices=["manual", "auto", "erp"])
    ap.add_argument("--auto", dest="auto_start", action="store_true", default=None)
    ap.add_argument(
        "--robots", dest="robot_count", type=int, default=0, help="Config'deki ilk N robotu kullan (0 = hepsi)"
    )
    ap.add_argument("--host", dest="api_host")
    ap.add_argument("--port", dest="api_port", type=int)
    ap.add_argument("--panel-dir", dest="panel_dir")
    ap.add_argument("--panel-host", dest="panel_host")
    ap.add_argument("--panel-port", dest="panel_port", type=int)
    ap.add_argument("--clock", choices=["bridge", "wall"])
    ap.add_argument("--bridge-token", dest="bridge_token")
    ap.add_argument(
        "--demo-history",
        dest="insights_demo_days",
        type=int,
        metavar="GUN",
        help="Ongoruler icin N gunluk sentetik gecmis uret (bos sistemde demo)",
    )
    ap.add_argument("--no-insights", dest="insights", action="store_false", default=None)
    ap.add_argument("--log-level", default="info")
    return ap.parse_args(argv)


async def serve(settings: FleetSettings) -> None:
    rt = FleetRuntime(settings)
    if len(rt.keys) == 0 and len(rt.users) == 0:
        log.error(
            "API anahtari ve panel kullanicisi yok: API istekleri 401 alir "
            "(fleet/scripts/gen_api_key.py, fleet/scripts/add_user.py)"
        )
    origins = {o.strip() for o in settings.cors_origins.split(",") if o.strip()}
    ctx = ApiContext(
        service=rt.svc,
        keys=rt.keys,
        users=rt.users,
        sessions=rt.sessions,
        cors_origins=origins,
        cookie_secure=settings.cookie_secure,
        log=rt.thread_log,
        runtime=rt,
        bridge_token=settings.bridge_token,
    )
    app = create_app(ctx, settings.panel_dir or None)
    servers = [uvicorn.Server(uvicorn_config(app, settings.api_host, settings.api_port))]
    if settings.panel_port:
        servers.append(uvicorn.Server(uvicorn_config(app, settings.panel_host, settings.panel_port)))
    rt.start()
    log.info(
        "Filo REST API v2: http://%s:%s/api/v2 (%d anahtar, %d panel kullanicisi)%s",
        settings.api_host,
        settings.api_port,
        len(rt.keys),
        len(rt.users),
        f"; panel: http://{settings.panel_host}:{settings.panel_port}" if settings.panel_port else "",
    )

    loop = asyncio.get_running_loop()

    def stop() -> None:
        for s in servers:
            s.should_exit = True

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop)
        except NotImplementedError:  # pragma: no cover (Windows)
            pass
    for s in servers:  # sinyalleri tek yerden yonet (iki sunucu da kapanmali)
        s.capture_signals = contextlib.nullcontext  # type: ignore[method-assign,assignment]
    try:
        await asyncio.gather(*(s.serve() for s in servers))
    finally:
        rt.stop()


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    logging.basicConfig(level=args.log_level.upper(), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    overrides = {k: v for k, v in vars(args).items() if k not in ("config", "log_level", "robot_count")}
    settings = FleetSettings.load(args.config, **overrides)
    if args.robot_count > 0:
        settings.robots = settings.robots[: args.robot_count]
        settings.homes = settings.homes[: args.robot_count]
    asyncio.run(serve(settings))


if __name__ == "__main__":
    main()
