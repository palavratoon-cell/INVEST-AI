# syntax=docker/dockerfile:1.7
# Contexto de build = raiz do repositório (para incluir infra/nginx). Ver docker-compose.yml.
# Build: Node 24 (Angular 22 exige Node ^22.22.3 || ^24.15.0 || >=26). Digests verificados em 2026-12-11.
FROM node:24.24.0-alpine3.25@sha256:0b019592717d952c939500c73f855a8441f7b6d0b9ad4b4cdcaf086c7de477c4 AS build
WORKDIR /app
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ .
RUN npm run build

FROM nginx:1.30.9-alpine@sha256:f4d899d80aace5e118306956588eb256be0a1bcac97058d98e4788cd1c9082d5
COPY --from=build /app/dist/frontend/browser /usr/share/nginx/html
COPY infra/nginx/default.conf /etc/nginx/conf.d/default.conf
EXPOSE 8080
