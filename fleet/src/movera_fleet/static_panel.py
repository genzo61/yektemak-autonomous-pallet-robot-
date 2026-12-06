"""Derlenmis web panelini (Fleet_Manegment_Web reposunun dist/ klasoru) API ile ayni kokenden sunar.

Ayni koken sayesinde oturum cerezi (HttpOnly + SameSite=Strict) calisir, CORS gerekmez.
Bilinmeyen (dosya olmayan) yollar istemci yonlendirmesi icin index.html'e duser; /api/ yollari
asla dusmez. Guvenlik basliklari api.app.ApiMiddleware'de eklenir.
"""

from __future__ import annotations

import os

from fastapi import FastAPI
from starlette.exceptions import HTTPException
from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope


class PanelFiles(StaticFiles):
    async def get_response(self, path: str, scope: Scope) -> Response:
        try:
            return await super().get_response(path, scope)
        except HTTPException as e:
            api = scope["path"].startswith("/api/")
            if e.status_code != 404 or api or ".." in path or "." in os.path.basename(path):
                raise
            return await super().get_response("index.html", scope)


def mount_panel(app: FastAPI, directory: str) -> None:
    directory = os.path.abspath(os.path.expanduser(directory))
    if not os.path.isfile(os.path.join(directory, "index.html")):
        raise RuntimeError(f"panel klasorunde index.html yok: {directory} (panel reposunda: npm run build)")
    app.mount("/", PanelFiles(directory=directory, html=True), name="panel")
