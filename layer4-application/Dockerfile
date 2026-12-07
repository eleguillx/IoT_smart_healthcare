FROM python:3.10-slim
WORKDIR /app
COPY app_layer4.py .
RUN pip install --no-cache-dir flask flask-cors requests pika
CMD ["python", "-u", "app_layer4.py"]
