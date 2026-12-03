FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

COPY requirements-dev.txt ./
RUN pip install --no-cache-dir -r requirements-dev.txt

COPY pyproject.toml README.md ./
COPY libs ./libs
COPY mocks ./mocks

RUN pip install --no-cache-dir -e .

EXPOSE 8099

CMD ["uvicorn", "mocks.server:app", "--host", "0.0.0.0", "--port", "8099"]
