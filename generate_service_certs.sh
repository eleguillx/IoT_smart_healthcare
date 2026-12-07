#!/usr/bin/env bash
set -euo pipefail

CA_CRT="certs/ca.crt"
CA_KEY="certs/ca.key"
OUT_BASE="certs/services"

if [[ ! -f "$CA_CRT" || ! -f "$CA_KEY" ]]; then
  echo "Erreur : $CA_CRT ou $CA_KEY introuvable."
  exit 1
fi

# Verrouille la clé privée de la CA sur l'hôte (jamais montée dans Docker)
chmod 600 "$CA_KEY"
rm -rf "$OUT_BASE"

declare -A SERVICES=(
  ["edge-esp32"]="DNS:edge-esp32"
  ["fog-gateway"]="DNS:fog-gateway,DNS:localhost,IP:127.0.0.1"
  ["mqtt-broker"]="DNS:mqtt-broker,DNS:localhost,IP:127.0.0.1"
  ["cloud-middleware"]="DNS:cloud-middleware,DNS:localhost,IP:127.0.0.1"
  ["application-layer"]="DNS:application-layer,DNS:localhost,IP:127.0.0.1"
  ["amqp-broker"]="DNS:amqp-broker,DNS:localhost,IP:127.0.0.1"
  ["business-layer"]="DNS:business-layer,DNS:localhost,IP:127.0.0.1"
)

for SVC in "${!SERVICES[@]}"; do
  DIR="$OUT_BASE/$SVC"
  mkdir -p "$DIR"

  # 1. Clé privée unique + CSR
  openssl genrsa -out "$DIR/$SVC.key" 2048 2>/dev/null
  openssl req -new -key "$DIR/$SVC.key" \
    -subj "/C=FR/O=HospitalIoT/OU=ZeroTrust/CN=$SVC" \
    -out "$DIR/$SVC.csr"

  # 2. Extensions X.509 (serverAuth + clientAuth pour mTLS + SAN dédié)
  cat <<EXT > "$DIR/$SVC.ext"
basicConstraints = CA:FALSE
keyUsage = digitalSignature, keyEncipherment
extendedKeyUsage = serverAuth, clientAuth
subjectAltName = ${SERVICES[$SVC]}
EXT

  # 3. Signature par ta CA locale
  openssl x509 -req -in "$DIR/$SVC.csr" \
    -CA "$CA_CRT" -CAkey "$CA_KEY" -CAcreateserial \
    -out "$DIR/$SVC.crt" -days 365 -sha256 -extfile "$DIR/$SVC.ext" 2>/dev/null

  # 4. Bundle PEM pour libcoap3 + copie publique de la CA uniquement
  cat "$DIR/$SVC.crt" "$DIR/$SVC.key" > "$DIR/$SVC.pem"
  cp "$CA_CRT" "$DIR/ca.crt"

  # 5. Alias internes pour compatibilité transparente avec L1..L5, Mosquitto et RabbitMQ
  ln -sf "$SVC.crt" "$DIR/server.crt"
  ln -sf "$SVC.key" "$DIR/server.key"
  ln -sf "$SVC.pem" "$DIR/server.pem"
  ln -sf "$SVC.crt" "$DIR/client.crt"
  ln -sf "$SVC.key" "$DIR/client.key"
  ln -sf "$SVC.pem" "$DIR/client.pem"

  rm -f "$DIR/$SVC.csr" "$DIR/$SVC.ext"
  chmod 644 "$DIR/$SVC.key" "$DIR/$SVC.crt" "$DIR/$SVC.pem" "$DIR/ca.crt"
  echo "[OK] Identité générée : $SVC (${SERVICES[$SVC]})"
done
