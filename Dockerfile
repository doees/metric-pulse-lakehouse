FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --upgrade pip && pip install -r requirements.txt

COPY pyproject.toml .
COPY src/ ./src/
COPY sql/ ./sql/
COPY api/ ./api/
COPY dashboard/ ./dashboard/
COPY .streamlit/ ./.streamlit/

RUN mkdir -p data/bronze data/silver data/gold data/quarantine reports && \
    python -m src.pipeline && \
    python -m src.evals_benchmark

EXPOSE 8002 8502

CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8002"]
