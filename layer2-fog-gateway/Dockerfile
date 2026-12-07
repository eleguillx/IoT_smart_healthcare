FROM python:3.10-slim-bookworm

RUN apt-get update && apt-get install -y --no-install-recommends \
    libcoap3-bin \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY subscriber.py .
RUN pip install --no-cache-dir paho-mqtt==1.6.1
CMD ["python", "-u", "subscriber.py"]
