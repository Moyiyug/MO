# Optional Docker sandbox backend (used only when Docker is present; the default backend is
# the host OS sandbox: bwrap / Seatbelt / Windows restricted token).
FROM python:3.12-slim
ARG PIP_INDEX_URL=https://pypi.org/simple
ENV PIP_INDEX_URL=${PIP_INDEX_URL} PIP_NO_CACHE_DIR=1
RUN apt-get update && apt-get install -y --no-install-recommends git ripgrep build-essential curl \
    && rm -rf /var/lib/apt/lists/*
RUN useradd -m -u 1000 mo
USER mo
