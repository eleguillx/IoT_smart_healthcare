#!/usr/bin/env bash
set -euo pipefail

echo "=== 1/4 Preparing sslkeys.log file ==="
[ -d "sslkeys.log" ] && rm -rf sslkeys.log
: > sslkeys.log
chmod 666 sslkeys.log

echo "=== 2/4 Generating local Certificate Authority (CA) ==="
mkdir -p certs
if [[ ! -f "certs/ca.crt" || ! -f "certs/ca.key" ]]; then
  openssl req -x509 -newkey rsa:2048 -nodes \
    -keyout certs/ca.key -out certs/ca.crt -days 365 \
    -subj "/C=FR/O=HospitalIoT/CN=HospitalIoT-Root-CA" 2>/dev/null
  chmod 600 certs/ca.key
fi

echo "=== 3/4 Generating the 7 Zero-Trust identities ==="
chmod +x generate_service_certs.sh
./generate_service_certs.sh

echo "=== 4/4 Building and starting the 7 containers ==="
docker compose up -d --build

NET_ID=$(docker network ls --filter name=iot-net --format "{{.ID}}" | awk 'NR==1')
echo ""
echo "=========================================================="
echo " System started!"
echo " - Layer 3 (Cloud Inspector) 			: https://localhost:5000/"
echo " - Layer 4 doctor (Dashboard of the doctor) 	: https://localhost:8080/doctor/index.html"
echo " - Layer 4 patient (Dashboard of the patient)	: https://localhost:8080/patient/index.html"
echo " - Layer 5 (AI Ops Center)   			: https://localhost:8081/"
echo " - RabbitMQ Admin            			: http://localhost:15672/"
echo " - Wireshark Interface       			: br-${NET_ID}"
echo " - TLS/DTLS Keylog File      			: $(pwd)/sslkeys.log"
echo "=========================================================="
