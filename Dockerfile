FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY main.py runtime_smoke.py ./

CMD ["functions-framework", "--target=whatsapp_webhook", "--signature-type=http", "--host=0.0.0.0"]
