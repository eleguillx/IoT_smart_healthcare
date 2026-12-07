FROM python:3.10-slim
WORKDIR /app
COPY app.py .
RUN pip install --no-cache-dir flask flask-cors paho-mqtt==1.6.1
CMD ["python", "-u", "app.py"]
