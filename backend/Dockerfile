FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/opt/claimshield/backend
WORKDIR /opt/claimshield
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 libsndfile1 ca-certificates && rm -rf /var/lib/apt/lists/*
COPY requirements.lock /tmp/requirements.lock
RUN pip install --no-cache-dir -r /tmp/requirements.lock
RUN useradd --create-home --uid 10001 claims && mkdir -p /var/lib/claimshield && chown claims:claims /var/lib/claimshield
COPY backend/app backend/app
COPY backend/scripts backend/scripts
COPY datasets datasets
COPY scripts scripts
USER claims
CMD ["uvicorn","app.main:app","--host","0.0.0.0","--port","8000","--no-access-log"]
