FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
      curl git jq openssh-client util-linux \
    && rm -rf /var/lib/apt/lists/*
