# Nginx with the dashboard built in (SDD 12.2). Build context: the repository root.
#   docker build -f deploy/compose/nginx.Dockerfile -t smarthotspot-nginx .
FROM node:22-alpine AS dashboard
WORKDIR /dashboard
COPY dashboard/package.json dashboard/package-lock.json ./
RUN npm ci
COPY dashboard/ ./
RUN npm run build

FROM nginx:1.27-alpine
COPY --from=dashboard /dashboard/dist /srv/dashboard
COPY deploy/nginx/smarthotspot.conf /etc/nginx/conf.d/default.conf
COPY deploy/nginx/smarthotspot-proxy.conf /etc/nginx/smarthotspot-proxy.conf
