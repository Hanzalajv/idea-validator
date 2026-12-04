FROM python:3.12-slim AS builder

WORKDIR /build

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY requirements-dev.txt pyproject.toml README.md ./
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements-dev.txt

COPY libs ./libs
RUN pip install --no-cache-dir --no-deps -e .


FROM python:3.12-slim AS runtime

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH"

RUN groupadd --gid 10001 appuser \
    && useradd --uid 10001 --gid appuser --no-create-home --shell /usr/sbin/nologin appuser

COPY --from=builder /opt/venv /opt/venv
COPY libs ./libs
COPY services/__init__.py ./services/__init__.py
COPY services/kb ./services/kb
COPY services/scouts ./services/scouts
COPY jobs/ingestion ./jobs/ingestion

RUN chown -R appuser:appuser /app

USER appuser

EXPOSE 8003

CMD ["uvicorn", "services.kb.src.main:app", "--host", "0.0.0.0", "--port", "8003"]
