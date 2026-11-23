# A hosted Analects peer (D51): `analects serve`, the MCP tools over HTTP behind GitHub sign-in.
#
#   docker build -t analects-peer .
#   docker run -p 8765:8765 -v analects-data:/data \
#     -e GITHUB_CLIENT_ID=… -e GITHUB_CLIENT_SECRET=… \
#     -e ANALECTS_PEER_KEY=/data/peer_key -e GITHUB_TOKEN_PUBLISH=… analects-peer
#
# /data holds analects-serve.yaml, the peer's graph, its sign-in state, its signing key
# and a clone of the dataset. Secrets come from the environment, never the image.
# See docs/guides/host-a-peer.md.

FROM python:3.13-slim

RUN apt-get update && apt-get install -y --no-install-recommends git openssh-client \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.8 /uv /usr/local/bin/uv

WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
COPY src/analects/packs/builtin ./packs
RUN uv sync --frozen --no-dev --extra serve

ENV ANALECTS_PACKS=/app/packs PATH="/app/.venv/bin:$PATH"
RUN useradd --create-home analects && mkdir -p /data && chown analects /data
USER analects
VOLUME /data
EXPOSE 8765
CMD ["analects", "serve", "--config", "/data/analects-serve.yaml"]
