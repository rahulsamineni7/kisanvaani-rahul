FROM python:3.12-slim

WORKDIR /app
COPY services/data_service/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY shared /app/shared
COPY services/data_service /app/services/data_service
COPY data /app/data

ENV PYTHONPATH=/app
EXPOSE 8001
CMD ["uvicorn", "services.data_service.main:app", "--host", "0.0.0.0", "--port", "8001"]
