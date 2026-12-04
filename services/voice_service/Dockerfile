FROM python:3.12-slim

WORKDIR /app
COPY services/voice_service/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY shared /app/shared
COPY services/voice_service /app/services/voice_service
COPY data /app/data

ENV PYTHONPATH=/app
EXPOSE 8003
CMD ["uvicorn", "services.voice_service.main:app", "--host", "0.0.0.0", "--port", "8003"]
