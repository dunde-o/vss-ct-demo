FROM python:3.12.16-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY tests/requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY provider/mapping.py tests/judge.py tests/runner.py tests/test_judge.py expectations.json ./
CMD ["python", "runner.py"]
