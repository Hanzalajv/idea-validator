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
    PATH="/opt/venv/bin:$PATH" \
    RUBRICS_DIR="/app/rubrics"

RUN groupadd --system appuser && useradd --system --gid appuser appuser

COPY --from=builder /opt/venv /opt/venv
COPY libs ./libs
COPY rubrics ./rubrics
COPY jobs ./jobs
COPY eval/results/baseline.json ./eval/results/baseline.json
COPY services/__init__.py ./services/__init__.py
COPY services/critic ./services/critic
COPY services/gateway ./services/gateway
COPY services/validators ./services/validators
COPY services/ideation ./services/ideation
COPY services/orchestrator ./services/orchestrator

RUN mkdir -p /app/eval/results && chown -R appuser:appuser /app

USER appuser

EXPOSE 8001

CMD ["uvicorn", "services.orchestrator.src.main:app", "--host", "0.0.0.0", "--port", "8001"]
