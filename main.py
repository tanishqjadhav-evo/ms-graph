"""
Entrypoint. Cloud Run sets $PORT; locally it defaults to 8080 (see app/config.py).

Run locally:
    uvicorn main:app --host 0.0.0.0 --port 8080 --reload

Run in the container (see Dockerfile):
    uvicorn main:app --host 0.0.0.0 --port ${PORT}
"""
from app.server import app  # noqa: F401  (exposed for uvicorn's `main:app`)
