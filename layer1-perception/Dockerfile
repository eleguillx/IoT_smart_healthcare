FROM python:3.10-slim-bookworm

RUN apt-get update && apt-get install -y --no-install-recommends \
    libcoap3-bin \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY dummy_patients.json .
COPY publisher.py .
CMD ["python", "-u", "publisher.py"]
