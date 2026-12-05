"""OpenAPI semasini koddan uretir: `uv run python -m movera_fleet.api.export [cikti.yaml]`.

Varsayilan cikti: ../docs/api/openapi.yaml (repo icinde). `--check` farki bulursa 1 ile cikar (CI)."""

from __future__ import annotations

import sys
from pathlib import Path

import yaml

from movera_fleet.api.app import ApiContext, create_app
from movera_fleet.auth import ApiKeys


class _NoSvc:
    """Sema uretimi icin servis gerekmez."""


def build_schema() -> dict:
    app = create_app(ApiContext(service=_NoSvc(), keys=ApiKeys()))  # type: ignore[arg-type]
    return app.openapi()


def dump(schema: dict) -> str:
    header = "# BU DOSYA URETILIR - elle duzenlemeyin: cd fleet && uv run python -m movera_fleet.api.export\n"
    return header + yaml.safe_dump(schema, sort_keys=False, allow_unicode=True, width=110)


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    check = "--check" in args
    args = [a for a in args if a != "--check"]
    out = Path(args[0]) if args else Path(__file__).resolve().parents[4] / "docs" / "api" / "openapi.yaml"
    text = dump(build_schema())
    if check:
        if not out.exists() or out.read_text() != text:
            print(f"{out} guncel degil: uv run python -m movera_fleet.api.export", file=sys.stderr)
            return 1
        return 0
    out.write_text(text)
    print(f"yazildi: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
