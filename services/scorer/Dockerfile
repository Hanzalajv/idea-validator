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
    RUBRICS_DIR="/app/rubrics" \
    SCORER_BACKEND="hosted" \
    LORA_ADAPTER_DIR="/app/models/scorer-qwen2.5-1.5b-lora/adapter" \
    LORA_BASE_MODEL="Qwen/Qwen2.5-1.5B-Instruct"

RUN groupadd --system appuser && useradd --system --gid appuser appuser

COPY --from=builder /opt/venv /opt/venv
COPY libs ./libs
COPY rubrics ./rubrics
COPY services/__init__.py ./services/__init__.py
COPY services/critic ./services/critic
COPY services/scorer ./services/scorer

RUN chown -R appuser:appuser /app

USER appuser

EXPOSE 8006

CMD ["uvicorn", "services.scorer.src.main:app", "--host", "0.0.0.0", "--port", "8006"]
