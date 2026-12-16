FROM node:26.13.0-bookworm-slim@sha256:add5c17c14752c54d2f3d519ec46a3815684d41c33f198bcb09fb998f7dcbf68 AS build
WORKDIR /app
RUN install -d -m 0755 /app/apps/web
RUN npm install --global --ignore-scripts pnpm@10.19.0
COPY --chown=0:0 --chmod=0644 package.json pnpm-lock.yaml pnpm-workspace.yaml ./
COPY --chown=0:0 --chmod=0644 apps/web/package.json ./apps/web/package.json
RUN pnpm install --frozen-lockfile
COPY --chown=0:0 --chmod=u=rwX,go=rX apps/web/ ./apps/web/
ENV NEXT_TELEMETRY_DISABLED=1 MIRA_DEPLOYMENT_BUILD=1 MIRA_API_BASE_URL=http://127.0.0.1:8000
RUN pnpm --filter @mira/web build

FROM node:26.13.0-bookworm-slim@sha256:add5c17c14752c54d2f3d519ec46a3815684d41c33f198bcb09fb998f7dcbf68 AS runtime
RUN groupadd --gid 10001 mira && useradd --uid 10001 --gid 10001 --no-create-home mira
WORKDIR /app
RUN install -d -m 0755 /app/infra/runtime
COPY --from=build --chown=0:0 --chmod=u=rwX,go=rX /app/apps/web/.next/standalone ./
COPY --from=build --chown=0:0 --chmod=u=rwX,go=rX /app/apps/web/.next/static ./apps/web/.next/static
COPY --from=build --chown=0:0 --chmod=u=rwX,go=rX /app/apps/web/public ./apps/web/public
COPY --chown=0:0 --chmod=0644 infra/runtime/web-start.mjs infra/runtime/web-runtime.mjs ./infra/runtime/
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 HOSTNAME=0.0.0.0 PORT=3000
USER 10001:10001
STOPSIGNAL SIGTERM
HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=3 CMD ["node", "-e", "fetch('http://127.0.0.1:3000/api/technical/live',{signal:AbortSignal.timeout(2000)}).then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"]
CMD ["node", "/app/infra/runtime/web-start.mjs"]
