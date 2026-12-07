# Multi-stage build for smaller production images.
# Stage 1: build dependencies in a disposable layer.
FROM python:3.12-slim AS builder

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /build

COPY requirements.txt .
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --upgrade pip \
    && pip install --prefix=/install -r requirements.txt

# Stage 2: runtime image — no build tools, no compilers.
FROM python:3.12-slim AS runtime

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

# Install only runtime libraries (no build-essential). The dist-upgrade
# pulls current security patches for base-image OS packages (e.g. zlib1g,
# curl, openssl) at build time instead of inheriting the tag's snapshot
# state. dist-upgrade (not plain upgrade) is required so a package can
# pull in new dependencies introduced by a security fix — plain upgrade
# would skip those and leave the patched package unconfigured.
#
# Remaining scan findings (grype --only-fixed, post-dist-upgrade) are all
# in the Python interpreter itself (3.12.16 → 14 Medium/Low CVEs, e.g.
# CVE-2026-3446, CVE-2025-12781). They are fixed in Python 3.13.x/3.14.x
# but NOT backported to the 3.12 line, so the only remediation is a
# base-image bump to python:3.13-slim — tracked as a separate PR because
# it needs CI build verification (torch/sentence-transformers wheels).
# The grype workflow's --only-fixed gate does not flag these because the
# Debian security tracker lists them as unfixed for the bookworm-python
# combination; Trivy's ignore-unfixed likewise excludes them.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
       libpq5 curl \
    && apt-get -y dist-upgrade \
    && rm -rf /var/lib/apt/lists/* /var/cache/apt/archives/*

# Copy installed Python packages from the builder stage.
COPY --from=builder /install /usr/local

# The builder's "pip install --upgrade pip" does not carry over (only the
# /install prefix is copied), so the runtime stage inherits the base tag's
# pip and setuptools. Upgrade pip here explicitly, then clear every
# setuptools dist-info before installing the patched version: the builder
# tree ships setuptools 84.2.1 (a torch dependency), so a plain "pip
# install --upgrade setuptools" would report "already satisfied" and leave
# the base image's stale setuptools-70.3.0.dist-info in place for Trivy to
# flag (3 CVEs fixed across 78.1.1 - 84.1.0).
RUN python -m pip install --no-cache-dir --upgrade "pip>=26.2.0" \
    && rm -rf /usr/local/lib/python3.12/site-packages/setuptools-*.dist-info \
    && python -m pip install --no-cache-dir --no-deps "setuptools>=84.1.0"

WORKDIR /app

COPY . .
RUN chmod +x entrypoint.sh

# The upload volume is mounted at /data/uploads (docker-compose.prod.yml,
# volume `uploads`, shared by the API colors and the ingest worker).
# Create the mount point here, owned by appuser: Docker seeds an empty
# named volume from the image directory, ownership included, so the
# non-root process can write to it. Without this, os.makedirs() under
# /data fails with PermissionError and every upload returns HTTP 500.
RUN useradd -m appuser \
    && mkdir -p /data/uploads \
    && chown -R appuser /app /data
USER appuser

EXPOSE 8000

CMD ["gunicorn", "config.wsgi:application", \
     "--bind", "0.0.0.0:8000", \
     "--workers", "3", \
     "--timeout", "60", \
     "--access-logfile", "-", \
     "--error-logfile", "-"]
