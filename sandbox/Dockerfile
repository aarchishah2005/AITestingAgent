FROM node:20-bookworm-slim

ENV NODE_PATH=/usr/local/lib/node_modules \
    NPM_CONFIG_UPDATE_NOTIFIER=false \
    NPM_CONFIG_FUND=false \
    NPM_CONFIG_AUDIT=false \
    CI=true \
    FORCE_COLOR=0

RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 make g++ ca-certificates \
    && rm -rf /var/lib/apt/lists/*

RUN npm install -g \
      jest@29 ts-jest@29 @types/jest@29 @types/node@20 jest-environment-jsdom@29 \
      vitest@2 jsdom@25 supertest@7 \
      eslint@9 typescript@5 ts-node@10 \
    && npm cache clean --force

RUN mkdir -p /work && chown node:node /work
USER node
WORKDIR /work
CMD ["node", "--version"]