FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir . \
    && useradd --create-home --uid 1000 monitor \
    && mkdir -p /data \
    && chown monitor:monitor /data

USER monitor
VOLUME ["/data"]
ENTRYPOINT ["messi-notify"]
CMD ["run"]
