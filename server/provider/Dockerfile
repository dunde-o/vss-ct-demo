FROM python:3.12.16-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY provider/requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY provider/mapping.py provider/provider.py provider/vehicle.py provider/controls.py provider/test_mapping.py provider/test_vehicle.py provider/test_faults.py ./
COPY data/vss_dbc.json data/Model3CAN.dbc data/candump-60s.log /data/
CMD ["python", "provider.py"]
