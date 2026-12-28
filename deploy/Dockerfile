FROM scratch AS cube-assets
FROM node:22-bookworm AS node-runtime
FROM python:3.12-bookworm
WORKDIR /opt/workbench
COPY --from=node-runtime /usr/local/bin/node /usr/local/bin/node
COPY --from=node-runtime /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/npm
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && apt-get update \
    && apt-get install -y --no-install-recommends tini \
    && groupadd --gid 10001 workbench \
    && useradd --uid 10001 --gid 10001 --create-home workbench
COPY agents/requirements.txt agents/requirements.txt
COPY ontology/semantic-runtime/requirements.lock ontology/semantic-runtime/requirements.lock
RUN python -m venv .venv \
    && .venv/bin/pip install --no-cache-dir -r agents/requirements.txt \
    && python -m venv ontology/semantic-runtime/.venv \
    && ontology/semantic-runtime/.venv/bin/pip install --no-cache-dir \
       -r ontology/semantic-runtime/requirements.lock
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/playwright-browsers
RUN .venv/bin/python -m playwright install --with-deps chromium \
    && chmod -R a+rX /opt/playwright-browsers
COPY web/package.json web/package-lock.json web/
COPY ontology/semantic-runtime/package.json ontology/semantic-runtime/package-lock.json ontology/semantic-runtime/
RUN npm --prefix web ci --no-audit --no-fund --registry=https://registry.npmjs.org --replace-registry-host=always --fetch-retries=1 --fetch-timeout=45000
# A verified, pre-downloaded Linux x64 binding is optional on restricted networks.
# Otherwise the locked package runs its standard installer.
RUN --mount=type=bind,from=cube-assets,target=/cube-assets,readonly \
    if test -f /cube-assets/native.tar.gz; then \
      echo 'ad6f4c392134e891020cffb5cfcaad6ed4fe65f292af541c52d2ccc7dd709a21  /cube-assets/native.tar.gz' | sha256sum -c - \
      && npm --prefix ontology/semantic-runtime ci --ignore-scripts --no-audit --no-fund --registry=https://registry.npmjs.org --replace-registry-host=always \
      && tar --no-same-owner -xzf /cube-assets/native.tar.gz -C ontology/semantic-runtime/node_modules/@cubejs-backend/native; \
    else \
      npm --prefix ontology/semantic-runtime ci --no-audit --no-fund --registry=https://registry.npmjs.org --replace-registry-host=always; \
    fi \
    && node -e "require('./ontology/semantic-runtime/node_modules/@cubejs-backend/native').loadNative()"
COPY . .
COPY --chmod=755 deploy/start-workbench.sh /usr/local/bin/start-workbench
COPY --chmod=755 deploy/dual-host/start-coordinator.sh /usr/local/bin/start-coordinator
COPY --chmod=755 deploy/dual-host/start-worker.sh /usr/local/bin/start-worker
COPY --chmod=755 ontology/semantic-runtime/run.sh ontology/semantic-runtime/run.sh
ENV WORKBENCH_EVIDENCE_DIR=/opt/workbench/examples PYTHONDONTWRITEBYTECODE=1
ARG RUNTIME_SHA256
ARG REVISION
LABEL org.opencontainers.image.revision=$REVISION
RUN actual="$(.venv/bin/python scripts/delivery_identity.py)" \
    && test -n "$actual" && test "${RUNTIME_SHA256:-$actual}" = "$actual" \
    && npm --prefix web run build \
    && chmod -R a+rX web/dist examples \
    && install -d -o 10001 -g 10001 web/node_modules/.vite-temp data/workbench data/coordinator data/worker
USER 10001:10001
EXPOSE 7100 18081 18082
ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["/usr/local/bin/start-workbench"]
