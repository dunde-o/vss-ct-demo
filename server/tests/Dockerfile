FROM python:3.12.16-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY tests/requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY provider/mapping.py provider/controls.py tests/judge.py tests/runner.py tests/expect.py tests/test_judge.py tests/test_expect.py expectations.json expected.json ./
COPY data/vss_dbc.json data/Model3CAN.dbc data/candump-60s.log /data/
CMD ["python", "runner.py"]
