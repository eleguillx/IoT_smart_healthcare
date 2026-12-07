#!/usr/bin/env bash
set -euo pipefail

echo "=== 1/4 Préparation du fichier sslkeys.log ==="
[ -d "sslkeys.log" ] && rm -rf sslkeys.log
: > sslkeys.log
chmod 666 sslkeys.log

echo "=== 2/4 Génération de l'Autorité de Certification (CA) locale ==="
mkdir -p certs
if [[ ! -f "certs/ca.crt" || ! -f "certs/ca.key" ]]; then
  openssl req -x509 -newkey rsa:2048 -nodes \
    -keyout certs/ca.key -out certs/ca.crt -days 365 \
    -subj "/C=FR/O=HospitalIoT/CN=HospitalIoT-Root-CA" 2>/dev/null
  chmod 600 certs/ca.key
fi

echo "=== 3/4 Génération des 7 identités Zero-Trust ==="
chmod +x generate_service_certs.sh
./generate_service_certs.sh

echo "=== 4/4 Construction et démarrage des 7 conteneurs ==="
docker compose up -d --build

NET_ID=$(docker network ls --filter name=iot-net --format "{{.ID}}" | head -n 1)
echo ""
echo "=========================================================="
echo " Système démarré !"
echo " - Layer 3 (Cloud Inspector) : https://localhost:5000/"
echo " - Layer 4 (Dashboards)      : https://localhost:8080/"
echo " - Layer 5 (Ops Center IA)   : https://localhost:8081/"
echo " - RabbitMQ Admin            : http://localhost:15672/"
echo " - Interface Wireshark       : br-${NET_ID}"
echo " - Fichier clés TLS          : $(pwd)/sslkeys.log"
echo "=========================================================="
