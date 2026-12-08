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

- **OS:** Linux (recommended for live Wireshark capture on `br-...`), macOS, or Windows 10/11 (with **WSL2 Ubuntu** + **Docker Desktop**).
- **Hardware:** 4 GB RAM minimum (8 GB recommended), 2 CPU cores, 5 GB free disk space.
- **Required Software on Host:**
  - [Git](https://git-scm.com/)
  - [Docker](https://docs.docker.com/get-docker/) + Docker Compose v2
  - `bash` and `openssl` *(pre-installed on Linux, macOS, and WSL2)*
  - *(No local Python or C compiler required — Python 3.10, `libcoap3`, `gcc`, and all libraries are installed inside the Docker containers.)*
- **Network:** Active internet connection for the initial build (Docker images, `apt`/`pip` packages, and `tcpdump` on Windows).
- **Optional Software:** Firefox or Google Chrome (dashboards) and Wireshark (network inspection).
- **Free Ports on Host Machine:** `5684/udp`, `8883`, `5000`, `8080`, `8081`, `5671`, `15672`.

---

## 🚀 Quick Installation & Launch (Linux / macOS)

Private keys and certificates are not stored in Git: the `setup.sh` script automatically generates the local Certificate Authority (`certs/ca.crt`), the **7 individual Zero-Trust certificates**, the `sslkeys.log` file, and starts all 7 containers.

```bash
git clone [https://github.com/eleguillx/IoT_smart_healthcare.git](https://github.com/eleguillx/IoT_smart_healthcare.git)
cd IoT_smart_healthcare
./setup.sh
```

*(For Windows, follow the dedicated [Windows Installation & Troubleshooting (WSL2)](#-windows-installation--troubleshooting-wsl2) section below.)*

---

## 🪟 Windows Installation & Troubleshooting (WSL2)

### 1. Configure Docker Desktop with WSL2 & Launch Ubuntu

1. Install **WSL2** (Ubuntu) from **PowerShell (Run as Administrator)**:
   ```powershell
   wsl --install
   ```
   Restart Windows when prompted and complete the Ubuntu user setup.
2. Install [Docker Desktop for Windows](https://www.docker.com/products/docker-desktop/).
3. Open **Docker Desktop → Settings**:
   - **General:** Check **Use the WSL 2 based engine**.
   - **Resources → WSL Integration:** Check **Enable integration with my default WSL distro** and toggle **ON** your Ubuntu distribution, then click **Apply & Restart**.
4. Launch Ubuntu from **PowerShell**:
   ```powershell
   wsl.exe -d Ubuntu
   ```

> **Important:** Inside Ubuntu, always clone the repository into the **WSL2 Linux filesystem** (e.g. `~/IoT_smart_healthcare`), **not** under `/mnt/c/...`. Running Docker bind mounts and shell scripts from `/mnt/c/` causes slow I/O, permission errors, and `CRLF` line-ending issues.

```bash
cd ~
git clone [https://github.com/eleguillx/IoT_smart_healthcare.git](https://github.com/eleguillx/IoT_smart_healthcare.git)
cd IoT_smart_healthcare
./setup.sh
```

### 2. Fix Docker Permission Denied Errors in WSL2

If `docker` returns `permission denied while trying to connect to the Docker daemon socket`, add your WSL2 user to the `docker` group:

```bash
sudo groupadd -f docker && sudo usermod -aG docker $USER
```

Apply the new group by running `newgrp docker` (or closing and reopening your WSL2 terminal). If the socket permission error persists inside WSL2, grant temporary access to the socket:

```bash
sudo chmod 666 /var/run/docker.sock
```

### 3. Free a Port Already Used by Windows (or Fix `/forwards/expose status: 500`)

If `./setup.sh` fails with `port is already allocated` or `ports are not available: ... /forwards/expose returned unexpected status: 500` (e.g. on port `8080`), run the following **Windows** commands from **PowerShell (Run as Administrator)** *(not inside the Ubuntu WSL2 shell — type `exit` first if you are inside WSL2)*:

1. **Find and stop any Windows process using the port:**
   ```powershell
   # Replace 8080 with the conflicting port
   Get-NetTCPConnection -LocalPort 8080 -ErrorAction SilentlyContinue |
     Select-Object LocalPort, State, OwningProcess, @{N="Process";E={(Get-Process -Id $_.OwningProcess -EA SilentlyContinue).ProcessName}}
   ```
   If a process is listed, stop it using its `OwningProcess` PID:
   ```powershell
   Stop-Process -Id <PID> -Force
   ```

2. **Reset Windows NAT (`winnat`) to release Hyper-V/WSL2 reserved ports (fixes `status: 500`):**
   ```powershell
   net stop winnat
   net start winnat
   ```

3. **Restart the failed container from Ubuntu (WSL2):**
   ```bash
   docker compose up -d application-layer
   ```

*(Fallback: if Windows still blocks port `8080`, change the host port mapping for `application-layer` in `docker-compose.yml` from `"8080:8080"` to `"8088:8080"` and re-run `docker compose up -d application-layer`.)*

### 4. Trust `certs/ca.crt` in Google Chrome (Windows)

Chrome on Windows uses the **Windows Certificate Store**. To remove HTTPS security warnings on ports `5000`, `8080`, and `8081`:

1. From your WSL2 project folder, open the `certs` directory in Windows File Explorer:
   ```bash
   explorer.exe certs
   ```
2. Double-click **`ca.crt`** → click **Install Certificate…**.
3. Select **Current User** (or **Local Machine**) → **Next**.
4. Select **Place all certificates in the following store** → click **Browse…** → choose **Trusted Root Certification Authorities** → **OK** → **Next** → **Finish**.
5. Confirm the security prompt, then **completely restart Chrome** (close all windows).

### 5. How to Restart When Something Breaks

- **Restart a single stuck service:**
  ```bash
  docker compose restart fog-gateway
  ```
- **Full clean reset** (fixes `Conflict. The container name "/..." is already in use` or stale certificates):
  ```bash
  docker compose down
  docker rm -f edge-esp32 fog-gateway mqtt-broker cloud-middleware application-layer amqp-broker business-layer 2>/dev/null || true
  ./setup.sh
  ```

### 6. Capturing & Viewing Decrypted Frames in Wireshark on Windows

On Windows, Docker's bridge interface (`br-...`) lives inside Docker Desktop's internal VM, so Wireshark on Windows cannot sniff it live. Capture the bridge traffic into a `.pcap` file from WSL2 and open it in Wireshark:

1. **Verify the Docker bridge interface** (BusyBox-compatible syntax):
   ```bash
   NET_ID=$(docker network ls --filter name=iot-net --format '{{.ID}}' | awk 'NR==1')
   docker run --rm --net=host alpine ip addr show dev "br-${NET_ID}"
   ```
2. **Start capturing packets into `iot_capture.pcap`:**
   ```bash
   docker run --rm --net=host -v "$PWD":/capture alpine \
     sh -c "apk add --no-cache -q tcpdump && exec tcpdump -U -i br-${NET_ID} -w /capture/iot_capture.pcap"
   ```
   Leave this terminal running while `tcpdump` listens.
3. **Trigger fresh TLS 1.3 handshakes for persistent connections:**
   In a **second WSL2 terminal** (`wsl.exe -d Ubuntu`), restart the services holding long-lived MQTTS/AMQPS connections:
   ```bash
   docker compose restart fog-gateway cloud-middleware business-layer
   ```
   *(CoAPS/DTLS 1.2 and Layer 4 AMQPS publications open a new session per cycle and decrypt automatically without a restart.)*

   Wait **10 seconds**, then press **`Ctrl+C`** in the first terminal to stop `tcpdump`.
4. **Configure decryption in Wireshark on Windows:**
   - Go to **Edit → Preferences → Protocols → TLS**.
   - Set **(Pre)-Master-Secret log filename** to your WSL2 `sslkeys.log` UNC path and click **OK**:
     ```text
     \\wsl.localhost\Ubuntu\home\<YOUR_WSL_USERNAME>\IoT_smart_healthcare\sslkeys.log
     ```
     *(On older Windows 10 builds, use `\\wsl$\` instead of `\\wsl.localhost\`.)*
   - *Note:* Wireshark's **DTLS** dissector automatically reads `CLIENT_RANDOM` keys from this same **TLS** keylog file—no separate DTLS setting is needed.
5. **Open the capture and apply the display filter:**
   ```bash
   explorer.exe iot_capture.pcap
   ```
   Use this filter in Wireshark to see all decrypted layers (**CoAPS, MQTTS, HTTPS, AMQPS**):
   ```text
   coap or mqtt or amqp or (http and not tcp.port == 15672)
   ```

---

## 🌐 Accessing the Dashboards

Once `./setup.sh` completes, open these URLs in your browser:

| Interface | URL | Credentials / Notes |
| :--- | :--- | :--- |
| **Layer 3 – Cloud Inspector** | `https://localhost:5000/` | Raw telemetry, risk scores, and critical flags |
| **Layer 4 – Doctor Portal** | `https://localhost:8080/doctor/index.html` | Clinician dashboard, telemetry monitoring, and medical commands |
| **Layer 4 – Patient Portal** | `https://localhost:8080/patient/index.html` | Patient view, fault/emergency simulation, and SOS triggers |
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

## 🔍 Wireshark Inspection & Decryption (Linux)

The system automatically exports both **TLS 1.3** and **DTLS 1.2** (`libsslkeylog.so` in `fog-gateway`) session keys to `sslkeys.log` so you can inspect all 5 layers in cleartext within Wireshark.

### 1. Identify the Network Interface to Capture
```bash
echo "br-$(docker network ls --filter name=iot-net --format '{{.ID}}' | awk 'NR==1')"
```

### 2. Configure TLS / DTLS Decryption
1. In Wireshark: **Edit → Preferences → Protocols → TLS**.
2. In **(Pre)-Master-Secret log filename**, select the `sslkeys.log` file at the root of the project, then click **OK** (Wireshark's DTLS dissector reads this same file automatically).
3. Start capturing on the **`br-...`** interface obtained in Step 1.
4. To capture the initial handshake of persistent connections (MQTTS and the AMQPS consumer), run while the capture is active:
   ```bash
   docker compose restart fog-gateway cloud-middleware business-layer
   ```

### 3. Useful Display Filters

| Goal | Wireshark Filter |
| :--- | :--- |
| **Entire secured stack (L1 → L5)** | `udp.port == 5684 or tcp.port in {8883, 5000, 8080, 5671, 8081}` |
| **All decrypted transactions (L1 → L5)** | `coap or mqtt or amqp or (http and not tcp.port == 15672)` |
| **Decrypted CoAPS / DTLS 1.2 (L1 ↔ L2)** | `coap` |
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
├── layer2-fog-gateway/         # Fog Gateway (CoAPS <-> MQTTS) + sslkeylog.c
├── layer3-cloud-middleware/    # Cloud storage, threshold engine & HTTPS Inspector
├── layer4-application/         # Doctor/Patient portals & AMQPS producer
└── layer5-business/            # AMQPS consumer, 3 ML models & Ops Center
```

---

## 🩺 Quick Troubleshooting

- **`PermissionError` or `IsADirectoryError` on `sslkeys.log`:** Delete the `sslkeys.log` directory created by mistake and re-run `./setup.sh`.
- **`Conflict. The container name "/..." is already in use`:** Remove leftover containers from another clone (`docker rm -f edge-esp32 fog-gateway mqtt-broker cloud-middleware application-layer amqp-broker business-layer`) and re-run `./setup.sh`.
- **`port is already allocated` error:** A local service is already using one of the required ports (`5000`, `8080`, `8081`, `8883`, `5671`, `15672`, or `5684/udp`). Stop the conflicting process or change the host port in `docker-compose.yml`.
- **Wireshark lists no interfaces on Linux:** Run `sudo wireshark` or add your user to the `wireshark` group (`sudo usermod -aG wireshark $USER` and log out/in).