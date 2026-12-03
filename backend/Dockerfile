FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

# libgl/glib are needed by OpenCV at runtime
RUN apt-get update && apt-get install -y --no-install-recommends libglib2.0-0 libgl1 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 1000 appuser

COPY requirements.txt requirements-ml.txt ./
RUN pip install -r requirements.txt
# CPU-only PyTorch to run the trained model (set INSTALL_ML=false for a smaller image without inference)
ARG INSTALL_ML=true
RUN if [ "$INSTALL_ML" = "true" ]; then \
      pip install -r requirements-ml.txt --index-url https://download.pytorch.org/whl/cpu; \
    fi

COPY alembic.ini .
COPY alembic ./alembic
COPY app ./app
RUN mkdir -p /app/var/uploads && chown -R appuser /app/var
USER appuser

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health').status==200 else 1)"
# Apply database migrations, then start the API.
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips='*'"]
