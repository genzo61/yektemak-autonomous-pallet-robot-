"""Filo backend ayarlari (eski fleet_manager ROS parametrelerinin karsiligi).

Kaynak sirasi: varsayilan < YAML dosyasi (`--config`) < ortam degiskenleri (`MOVERA_FLEET_*`) < CLI.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ZONES = ("inbound", "storage", "production", "outbound")
DEFAULT_DB = os.path.join("~", ".local", "share", "movera", "fleet.db")
DEFAULT_EVENTS = os.path.join("~", ".config", "movera", "webhooks.yaml")


class Dims(BaseModel):
    robot_length: float = 0.80
    robot_width: float = 0.38
    load_length: float = 1.20
    load_width: float = 0.80


class FleetSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MOVERA_FLEET_", env_nested_delimiter="__", extra="ignore")

    # Saha ve robotlar
    stations_file: str = Field(description="Istasyon duzeni (ROS paketi config/*stations.yaml)")
    robots: list[str] = ["robot1", "robot2"]
    homes: list[str] = ["CH_1", "CH_2"]
    auto_start: bool = False
    battery_low: float = 30.0
    battery_ok: float = 80.0
    auto_process_time: float = 45.0
    auto_ship_time: float = 30.0
    wait_points: dict[str, list[float]] = Field(default_factory=lambda: {z: [0.0, 0.0, 0.0] for z in ZONES})
    payload_kg: float = 0.0
    # Karma filo: robot -> tasiyabildigi yuk tipleri (pallet | stand; yoksa pallet) ve kapasite (kg)
    load_types: dict[str, list[str]] = Field(default_factory=dict)
    robot_payload_kg: dict[str, float] = Field(default_factory=dict)
    dims: Dims = Field(default_factory=Dims)
    profile: str = "small"

    # Kalicilik ve mod
    db_path: str = DEFAULT_DB  # "" = bellek modu (kalicilik yok)
    database_url: str = ""  # SQLAlchemy URL (bos: db_path sqlite); bkz. movera_fleet.db
    fresh_db: bool = False
    mode: Literal["manual", "auto", "erp"] = "manual"
    resume_dispatch_on_restore: bool = False
    resume_timeout: float = 60.0
    sync_sim_pallets: bool = False
    erp_locations_file: str = ""

    # HTTP
    api_v2: bool = True
    api_host: str = "127.0.0.1"
    api_port: int = 8091
    panel_host: str = "0.0.0.0"
    panel_port: int = 0  # 0 = ayri panel dinleyicisi yok
    panel_dir: str = ""  # derlenmis web paneli (Fleet_Manegment_Web reposunun dist/ klasoru); bos = sunulmaz
    cors_origins: str = ""
    api_keys_file: str = ""
    events_file: str = ""
    users_file: str = ""
    cookie_secure: bool = False

    # Ongoruler (ML) ve bakim
    insights: bool = True
    insights_demo_days: int = 0  # >0: bos sistemde N gunluk sentetik gecmis uret (demo / egitim)

    # ROS koprusu
    clock: Literal["bridge", "wall"] = "wall"  # bridge: filo saati = kopruden gelen simulasyon saati
    bridge_token: str = ""  # bos: kopru ucu kapali
    tick_period: float = 0.5

    @classmethod
    def load(cls, path: str | None = None, **overrides: Any) -> FleetSettings:
        data: dict[str, Any] = {}
        if path:
            raw = yaml.safe_load(Path(path).expanduser().read_text()) or {}
            # Eski ROS bicimi de kabul edilir: fleet_manager: ros__parameters: {...}
            if "fleet_manager" in raw:
                raw = raw["fleet_manager"].get("ros__parameters", {})
            data.update(raw)
        data.update({k: v for k, v in overrides.items() if v is not None})
        data.pop("use_sim_time", None)
        return cls(**data)
