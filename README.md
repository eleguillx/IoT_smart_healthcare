# 🏥 IoT Health Architecture – 5-Layer Zero-Trust System

A complete **5-layer** medical IoT architecture (from Edge perception to Artificial Intelligence triage and HIPAA auditing), fully containerized with Docker and secured end-to-end by a **Zero-Trust PKI** (**1 unique key pair per service**, **strict TLS 1.3** on all TCP streams, and **DTLS 1.2 mTLS** on constrained UDP).

---

## 📐 System Architecture

```mermaid
flowchart LR
    classDef layer fill:#1e293b,stroke:#38bdf8,stroke-width:2px,color:#f8fafc
    classDef broker fill:#312e81,stroke:#a78bfa,stroke-width:2px,color:#f8fafc
    classDef user fill:#334155,stroke:#cbd5e1,stroke-width:1.5px,color:#f8fafc

    subgraph IOTNET["Private Docker Network: iot-net · Zero-Trust PKI (1 unique certificate / service)"]
        direction LR

        L1["<b>L1 · edge-esp32</b><br/>Sensors & Pump<br/><i>:5684/udp</i>"]:::layer
        L2["<b>L2 · fog-gateway</b><br/>Fog Gateway<br/><i>:5684/udp</i>"]:::layer
        MQTT(("<b>mqtt-broker</b><br/>Mosquitto<br/><i>:8883/tcp</i>")):::broker
        L3["<b>L3 · cloud-middleware</b><br/>Thresholds & Storage<br/><i>:5000/tcp</i>"]:::layer
        L4["<b>L4 · application-layer</b><br/>Web Portals<br/><i>:8080/tcp</i>"]:::layer
        AMQP(("<b>amqp-broker</b><br/>RabbitMQ<br/><i>:5671/tcp</i>")):::broker
        L5["<b>L5 · business-layer</b><br/>AI & HIPAA Audit<br/><i>:8081/tcp</i>"]:::layer

        L1 <== "CoAPS<br/>DTLS 1.2 mTLS" ==> L2
        L2 <== "MQTTS<br/>TLS 1.3 mTLS" ==> MQTT
        MQTT <== "MQTTS<br/>TLS 1.3 mTLS" ==> L3
        L3 <== "HTTPS<br/>TLS 1.3" ==> L4
        L4 == "AMQPS<br/>TLS 1.3 mTLS" ==> AMQP
        AMQP == "AMQPS<br/>TLS 1.3 mTLS" ==> L5
        L5 -. "AI Decisions<br/>HTTPS TLS 1.3" .-> L4
    end

    UI["<b>Browsers</b><br/>Clinicians / Admin"]:::user
    UI -. "HTTPS :5000 / :8080 / :8081" .-> L4
```

### Overview of the 7 Containers

| Container | Layer | Role | Port(s) | Protocol & Security |
| :--- | :--- | :--- | :--- | :--- |
| **`edge-esp32`** | Layer 1 (Perception) | Sensor simulation (MAX30205, glucose, MPU6050, SOS) + insulin pump | `5684/udp` *(internal)* | **CoAPS** · DTLS 1.2 mTLS |
| **`fog-gateway`** | Layer 2 (Fog) | Local gateway, rolling average, CoAPS ↔ MQTTS translation | `5684/udp` | **CoAPS** (DTLS 1.2) + **MQTTS** (TLS 1.3 mTLS) |
| **`mqtt-broker`** | Layer 2/3 (Mosquitto) | Pub/Sub Broker (`hospital/telemetry/#` & `hospital/commands/#`) | `8883/tcp` | **MQTTS** · Strict TLS 1.3 mTLS |
| **`cloud-middleware`** | Layer 3 (Cloud) | Threshold engine, JSON storage, REST API & Cloud Inspector | `5000/tcp` | **MQTTS** + **HTTPS** · Strict TLS 1.3 |
| **`application-layer`** | Layer 4 (Application) | Doctor/Patient portals, command dispatch, RabbitMQ publishing | `8080/tcp` | **HTTPS** + **AMQPS** · TLS 1.3 |
| **`amqp-broker`** | Layer 4/5 (RabbitMQ) | Reliable queue `hipaa_triage_queue` + management console | `5671/tcp`, `15672/tcp` | **AMQPS** · TLS 1.3 mTLS + HTTP Admin |
| **`business-layer`** | Layer 5 (Business / AI) | 3 clinical triage ML models, HIPAA audit, *Approve & Execute* loop | `8081/tcp` | **AMQPS** + **HTTPS** · TLS 1.3 |

---

## 💻 Prerequisites

- **OS:** Linux (recommended for Wireshark capture on `br-...`), macOS, or Windows 10/11 (with **WSL2** and **Git Bash**).
- **Hardware:** 4 GB RAM minimum (8 GB recommended), 2 CPU cores, 5 GB free disk space.
- **Required Software:**
  - [Git](https://git-scm.com/)
  - [Docker](https://docs.docker.com/get-docker/) + Docker Compose v2
  - `openssl` (pre-installed on Linux/macOS, included in Git Bash on Windows)
- **Optional Software:** Firefox (dashboards) and Wireshark (network inspection).
- **Free Ports on Host Machine:** `5684/udp`, `8883`, `5000`, `8080`, `8081`, `5671`, `15672`.

---

## 🚀 Quick Installation & Launch (1 Command)

Private keys and certificates are not stored in Git: the `setup.sh` script automatically generates the local Certificate Authority (`certs/ca.crt`), the **7 individual Zero-Trust certificates**, the `sslkeys.log` file, and starts all 7 containers.

```bash
git clone [https://github.com/](https://github.com/)<YOUR_USER>/<YOUR_REPO>.git
cd <YOUR_REPO>
./setup.sh
```

> **Windows Note:** Run these commands in **Git Bash** or a **WSL2** terminal with Docker Desktop running.

---

## 🌐 Accessing the Dashboards (Firefox)

Once `./setup.sh` completes, open these URLs in your browser's address bar:

| Interface | URL | Credentials / Notes |
| :--- | :--- | :--- |
| **Layer 3 – Cloud Inspector** | `https://localhost:5000/` | Raw telemetry, risk scores, and critical flags |
| **Layer 4 – Doctor & Patient Portals** | `https://localhost:8080/` | Main dashboard, fault/emergency simulation, and commands |
| **Layer 5 – Hospital Operations Center (AI)** | `https://localhost:8081/` | ML triage, HIPAA audit, and *Approve & Execute* button |
| **RabbitMQ Management (Lab)** | `http://localhost:15672/` | User: `hospital_svc` · Pass: `HospitalAmqp2026!` |

### Opening Pages Without Security Warnings in Firefox

To make Firefox automatically trust your local certificates (valid padlock on ports `5000`, `8080`, and `8081`):

1. Type **`about:preferences#privacy`** in Firefox's address bar.
2. Scroll down to the **Certificates** section → click **View Certificates…**.
3. Open the **Authorities** tab → click **Import…**.
4. Select the **`certs/ca.crt`** file generated in the project folder.
5. Check **Trust this CA to identify websites** → **OK**.

---

## 🛠️ Useful Commands (Logs, IPs, Management)

### Check the Status of the 7 Containers
```bash
docker compose ps
```

### View Logs
```bash
# Follow logs for a specific service in real time (Ctrl+C to exit)
docker logs -f fog-gateway
docker logs -f cloud-middleware
docker logs -f application-layer
docker logs -f business-layer
docker logs -f edge-esp32

# Show the last 5 lines from all application layers
for c in edge-esp32 fog-gateway cloud-middleware application-layer business-layer; do
  echo "=== $c ==="
  docker logs --tail 5 "$c"
done
```

### View Assigned IP Addresses on `iot-net`
```bash
docker inspect -f '{{.Name}} -> {{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' $(docker compose ps -q)
```

### Restart or Stop the System
```bash
# Restart a specific service
docker compose restart fog-gateway

# Stop and remove containers and the virtual network
docker compose down

# Rebuild and restart after code changes
docker compose up -d --build
```

---

## 🔍 Wireshark Inspection & Decryption

The system automatically exports TLS 1.3 session keys to `sslkeys.log` so you can inspect application-layer transactions in cleartext within Wireshark.

### 1. Identify the Network Interface to Capture
```bash
echo "br-$(docker network ls --filter name=iot-net --format '{{.ID}}' | head -n 1)"
```

### 2. Configure TLS 1.3 Decryption
1. In Wireshark: **Edit → Preferences → Protocols → TLS**.
2. In **(Pre)-Master-Secret log filename**, select the `sslkeys.log` file at the root of the project, then click **OK**.
3. Start capturing on the **`br-...`** interface obtained in Step 1.
4. To capture the initial handshake of persistent connections (MQTTS and the AMQPS consumer), run while the capture is active:
   ```bash
   docker compose restart fog-gateway cloud-middleware business-layer
   ```

### 3. Useful Display Filters

| Goal | Wireshark Filter |
| :--- | :--- |
| **Entire secured stack (L1 → L5)** | `udp.port == 5684 or tcp.port in {8883, 5000, 8080, 5671, 8081}` |
| **All decrypted transactions** | `mqtt or amqp or (http and not tcp.port == 15672)` |
| **CoAPS / DTLS 1.2 (L1 ↔ L2)** *(remains encrypted)* | `dtls` |
| **Decrypted MQTTS (L2 ↔ Mosquitto ↔ L3)** | `mqtt` |
| **Decrypted HTTPS API (L4 ↔ L3)** | `http and tcp.port == 5000` |
| **Decrypted AMQPS (L4 ↔ RabbitMQ ↔ L5)** | `amqp` |
| **Individual X.509 certificates (Zero-Trust)** | `tls.handshake.certificate or dtls.handshake.certificate` |
| **Zero cleartext leak proof** *(with `sslkeys.log` disabled = 0 packets)* | `(http or mqtt or amqp or coap) and not tcp.port == 15672` |

---

## 🔐 Security Verification (CLI)

**Verify that all 7 services have distinct identities and SHA-256 fingerprints:**
```bash
for s in edge-esp32 fog-gateway mqtt-broker cloud-middleware application-layer amqp-broker business-layer; do
  echo "=== $s ==="
  openssl x509 -in "certs/services/$s/$s.crt" -noout -subject -fingerprint -sha256
done
```

**Verify that Mosquitto rejects TLS 1.2 and enforces TLS 1.3:**
```bash
# Must fail (tlsv1 alert protocol version)
openssl s_client -connect localhost:8883 -tls1_2 -CAfile certs/ca.crt \
  -cert certs/services/fog-gateway/fog-gateway.crt \
  -key certs/services/fog-gateway/fog-gateway.key </dev/null 2>&1 | grep -E "Protocol|alert|error"

# Must succeed (Protocol: TLSv1.3)
openssl s_client -connect localhost:8883 -tls1_3 -CAfile certs/ca.crt \
  -cert certs/services/fog-gateway/fog-gateway.crt \
  -key certs/services/fog-gateway/fog-gateway.key </dev/null 2>&1 | grep -E "Protocol|Cipher|subject"
```

---

## 📁 Repository Structure

```text
.
├── docker-compose.yml          # Orchestration of the 7 containers and iot-net
├── setup.sh                    # 1-click setup script (CA, certs, build, up)
├── generate_service_certs.sh   # Zero-Trust PKI generation (1 key/service + symlinks)
├── mosquitto.conf              # Mosquitto configuration (strict MQTTS TLS 1.3 mTLS)
├── rabbitmq/rabbitmq.conf      # RabbitMQ configuration (AMQPS TLS 1.3 mTLS)
├── layer1-perception/          # ESP32 sensors & CoAPS/DTLS client/server
├── layer2-fog-gateway/         # Fog Gateway (CoAPS <-> MQTTS)
├── layer3-cloud-middleware/    # Cloud storage, threshold engine & HTTPS Inspector
├── layer4-application/         # Doctor/Patient portals & AMQPS producer
└── layer5-business/            # AMQPS consumer, 3 ML models & Ops Center
```

---

## 🩺 Quick Troubleshooting

- **`PermissionError` or `IsADirectoryError` on `sslkeys.log`:** Delete the `sslkeys.log` directory created by mistake and re-run `./setup.sh`.
- **`port is already allocated` error:** A local service is already using one of the required ports (`5000`, `8080`, `8081`, `8883`, `5671`, `15672`, or `5684/udp`). Stop the conflicting process or change the host port in `docker-compose.yml`.
- **Wireshark lists no interfaces on Linux:** Run `sudo wireshark` or add your user to the `wireshark` group (`sudo usermod -aG wireshark $USER` and log out/in).
