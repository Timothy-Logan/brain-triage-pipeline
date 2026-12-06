FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    TF_CPP_MIN_LOG_LEVEL=2

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app.py .
COPY brain_tumor_mobilenetv2_model.keras .

RUN useradd --create-home appuser
USER appuser

CMD exec uvicorn app:app --host 0.0.0.0 --port ${PORT:-8080}
