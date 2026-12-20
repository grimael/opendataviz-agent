# syntax=docker/dockerfile:1

# --- Build stage: static assets -------------------------------------------
FROM node:22-alpine AS build

WORKDIR /app

# Only the public build-time variable is accepted; never pass an LLM key to
# a Vite build (every VITE_* value ends up in the browser bundle).
ARG VITE_API_BASE_URL=""
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL}

COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund

COPY tsconfig.json vite.config.ts index.html ./
COPY public/ public/
COPY src/ src/

RUN npm run build

# --- Runtime stage: static site behind nginx ------------------------------
FROM nginx:1.27-alpine

RUN rm -f /etc/nginx/conf.d/default.conf
COPY nginx.conf /etc/nginx/conf.d/opendataviz.conf
COPY --from=build /app/dist /usr/share/nginx/html

EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
    CMD wget -q -O /dev/null http://127.0.0.1:8080/healthz || exit 1

CMD ["nginx", "-g", "daemon off;"]
