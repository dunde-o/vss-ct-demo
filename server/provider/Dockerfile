FROM python:3.12.16-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY mapping.py provider.py vehicle.py controls.py test_mapping.py test_vehicle.py test_faults.py ./
CMD ["python", "provider.py"]
