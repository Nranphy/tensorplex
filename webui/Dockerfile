# Dedicated static WebUI build stage (consumed in-graph by docker-bake.hcl)
ARG NODE_IMAGE=node:22-alpine
FROM ${NODE_IMAGE} AS builder

WORKDIR /webui
RUN corepack enable && corepack prepare pnpm@10 --activate
COPY webui/package.json webui/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY webui ./
RUN pnpm run build

FROM scratch
COPY --from=builder /webui/dist /dist
