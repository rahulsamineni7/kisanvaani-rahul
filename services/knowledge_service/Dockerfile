FROM python:3.12-slim

WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 && rm -rf /var/lib/apt/lists/*
COPY services/knowledge_service/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY shared /app/shared
COPY services/knowledge_service /app/services/knowledge_service
COPY data /app/data

ENV PYTHONPATH=/app
EXPOSE 8002
CMD ["uvicorn", "services.knowledge_service.main:app", "--host", "0.0.0.0", "--port", "8002"]
