FROM python:3.12.16-slim AS runtime
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY gateway.py ./
COPY recordings ./recordings
CMD ["python", "gateway.py"]

FROM runtime AS test
COPY requirements-dev.txt .
RUN python -m pip install --no-cache-dir -r requirements-dev.txt
COPY test_gateway.py smoke.py live_smoke.py ./
USER 10001:10001

FROM runtime AS production
USER 10001:10001
