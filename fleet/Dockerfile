# syntax=docker/dockerfile:1
# Movera filo backend'i (FastAPI). Baglam: fleet/ (depodan bagimsiz derlenebilir).
#   docker build -t movera-fleet fleet/
ARG PYTHON_IMAGE=python:3.12.16-slim-trixie
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13.13

FROM ${UV_IMAGE} AS uv

FROM ${PYTHON_IMAGE} AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /src
# Once sadece bagimliliklar (katman onbellegi)
COPY pyproject.toml uv.lock README.md ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-install-project --extra mqtt
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-editable --extra mqtt

FROM ${PYTHON_IMAGE} AS runtime
LABEL org.opencontainers.image.title="movera-fleet" \
      org.opencontainers.image.description="Movera filo backend'i (REST API v2, canli WebSocket, ROS koprusu ucu)" \
      org.opencontainers.image.licenses="Apache-2.0"
RUN groupadd --system --gid 10001 movera \
 && useradd --system --uid 10001 --gid movera --home-dir /home/movera --create-home movera \
 && mkdir -p /data /etc/movera && chown movera:movera /data
COPY --from=build /opt/venv /opt/venv
COPY scripts/add_user.py scripts/gen_api_key.py /opt/movera/scripts/
COPY alembic.ini /opt/movera/
COPY alembic /opt/movera/alembic
# Ornek saha (ROS'suz deneme icin). docker compose ROS paketinin config/ klasorunu /etc/movera'ya baglar.
COPY tests/data/stations.yaml tests/data/erp_locations.yaml /etc/movera/
COPY --chmod=0755 docker/entrypoint.sh /usr/local/bin/movera-entrypoint
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    MOVERA_USERS_FILE=/data/users.yaml \
    MOVERA_FLEET_USERS_FILE=/data/users.yaml \
    MOVERA_FLEET_DB_PATH=/data/fleet.db \
    MOVERA_FLEET_STATIONS_FILE=/etc/movera/stations.yaml \
    MOVERA_FLEET_ERP_LOCATIONS_FILE=/etc/movera/erp_locations.yaml
USER movera
WORKDIR /home/movera
VOLUME ["/data"]
EXPOSE 8091
HEALTHCHECK --interval=15s --timeout=3s --start-period=20s --retries=3 \
  CMD ["python", "-c", "import sys,urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8091/healthz', timeout=2).status == 200 else 1)"]
ENTRYPOINT ["movera-entrypoint"]
CMD ["movera-fleet", "--host", "0.0.0.0", "--port", "8091"]
