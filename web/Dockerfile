# syntax=docker/dockerfile:1
# Movera operator paneli: Vite derlemesi + nginx (root olmayan). Baglam: web/.
#   docker build -t movera-web web/
# /api/ (REST + WebSocket) istekleri FLEET_UPSTREAM'e (varsayilan fleet:8091) aktarilir.
ARG NODE_IMAGE=node:22.23.5-alpine3.25
ARG NGINX_IMAGE=nginxinc/nginx-unprivileged:1.30-alpine

FROM ${NODE_IMAGE} AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci --no-audit --no-fund
COPY . .
RUN npm run build

FROM ${NGINX_IMAGE} AS runtime
LABEL org.opencontainers.image.title="movera-web" \
      org.opencontainers.image.description="Movera operator paneli (nginx)" \
      org.opencontainers.image.licenses="Apache-2.0"
ENV FLEET_UPSTREAM=fleet:8091
COPY docker/nginx.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
  CMD ["wget", "-q", "-O", "/dev/null", "http://127.0.0.1:8080/nginx-health"]
