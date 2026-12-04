FROM python:3.12-slim

WORKDIR /app
COPY services/vision_service/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY shared /app/shared
COPY services/vision_service /app/services/vision_service

ENV PYTHONPATH=/app
EXPOSE 8005
CMD ["uvicorn", "services.vision_service.main:app", "--host", "0.0.0.0", "--port", "8005"]
