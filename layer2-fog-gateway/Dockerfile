FROM python:3.10-slim-bookworm

RUN apt-get update && apt-get install -y --no-install-recommends \
    libcoap3-bin \
    ca-certificates \
    gcc \
    libc6-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY sslkeylog.c .
RUN gcc -shared -fPIC -std=gnu11 -U_FORTIFY_SOURCE sslkeylog.c -o /app/libsslkeylog.so -ldl

COPY subscriber.py .
RUN pip install --no-cache-dir paho-mqtt==1.6.1
CMD ["python", "-u", "subscriber.py"]
