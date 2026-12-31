# Stage 1: Build dependencies
FROM python:3.12-slim AS builder

WORKDIR /build

COPY requirements-lock.txt .
# pip does not retry an HTTP 200 response with an empty body. Retry downloads
# separately, then install offline with the same locked hashes.
RUN --mount=type=tmpfs,target=/wheels set -eu; \
    python -m venv /opt/venv; \
    for attempt in 1 2 3; do \
        if /opt/venv/bin/pip download --no-cache-dir --require-hashes \
            --dest /wheels -r requirements-lock.txt; then break; fi; \
        if [ "$attempt" -eq 3 ]; then exit 1; fi; \
        echo "Dependency download failed (attempt $attempt/3). Retrying..." >&2; \
        sleep "$((attempt * 2))"; \
    done; \
    /opt/venv/bin/pip install --no-cache-dir --no-index --find-links=/wheels \
        --require-hashes -r requirements-lock.txt; \
    /opt/venv/bin/pip check

# Stage 2: Production runtime
FROM python:3.12-slim AS runner

WORKDIR /app

# Create non-root user and group
RUN addgroup --system --gid 1001 appgroup && \
    adduser --system --uid 1001 --gid 1001 appuser

# Copy installed python dependencies from builder
COPY --from=builder /opt/venv /opt/venv

# Copy application source
COPY . .

# Ensure app directory permissions
RUN chown -R appuser:appgroup /app

USER appuser
ENV PATH="/opt/venv/bin:$PATH"
ENV PYTHONUNBUFFERED=1

EXPOSE 8000
ENV FORWARDED_ALLOW_IPS=""

CMD ["sh", "-c", "if [ -n \"$FORWARDED_ALLOW_IPS\" ]; then exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips \"$FORWARDED_ALLOW_IPS\"; else exec uvicorn app.main:app --host 0.0.0.0 --port 8000; fi"]
