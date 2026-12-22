# Ein öffentlicher Container für beide Oberflächen:
#   /          Admin (frontend)
#   /ziel/     Demo-Zielsystem (ticket_frontend), Daten nur über das Backend
#   /api/      Weiterleitung an backend:8000
#   /health    Lebenszeichen des Containers
#
# BASE_PATH ist der öffentliche Pfad, unter dem der Reverse-Proxy die App ausliefert,
# z. B. /inbound/app/ auf raum5.tech. Der Proxy entfernt das Präfix, nginx hier dient immer ab /.
ARG BASE_PATH=/

FROM node:22-alpine AS admin
ARG BASE_PATH
WORKDIR /app
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN BASE_PATH="$BASE_PATH" npm run build

FROM node:22-alpine AS target
ARG BASE_PATH
WORKDIR /app
COPY ticket_frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY ticket_frontend/ ./
RUN BASE_PATH="$BASE_PATH" npm run build

# Läuft ohne root (uid 101) und lauscht auf einem unprivilegierten Port.
# stable-alpine: aktuelle stabile nginx-Version (derzeit 1.30) mit Sicherheitsupdates; beim Bauen neu ziehen.
FROM nginxinc/nginx-unprivileged:stable-alpine
ARG BASE_PATH
# Adresse oder Netz (CIDR) des vorgeschalteten Reverse-Proxys; nur ihm wird X-Forwarded-* geglaubt
ENV TRUSTED_PROXY=127.0.0.1/32
# Für die Content-Security-Policy (csp.envsh): Pfad aus dem Build, öffentliche Adresse zur Laufzeit
ENV BASE_PATH=$BASE_PATH
ENV PUBLIC_BASE_URL=
COPY --from=admin /app/dist /usr/share/nginx/html
COPY --from=target /app/dist /usr/share/nginx/html/ziel
COPY docker/frontend/security-headers.conf /etc/nginx/snippets/security-headers.conf
COPY docker/frontend/default.conf.template /etc/nginx/templates/default.conf.template
COPY --chmod=0755 docker/frontend/csp.envsh /docker-entrypoint.d/18-inbound-csp.envsh
EXPOSE 5173
HEALTHCHECK --interval=30s --timeout=5s CMD wget -q -O /dev/null http://127.0.0.1:5173/health || exit 1
