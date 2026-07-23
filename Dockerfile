FROM python:3.12-slim

# Prevent .pyc files and enable unbuffered logs (important for Cloud Run logging)
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY main.py .

# Cloud Run injects $PORT; default to 8080 for local `docker run`
ENV PORT=8080
EXPOSE 8080

# Run as a non-root user
RUN useradd -m appuser
USER appuser

CMD exec uvicorn main:app --host 0.0.0.0 --port ${PORT} --workers 1
