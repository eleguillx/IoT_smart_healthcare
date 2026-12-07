# 🏥 IoT Health Architecture – 5-Layer Zero-Trust System

Architecture IoT médicale complète en **5 couches** (de la perception Edge jusqu'au triage par Intelligence Artificielle et l'audit HIPAA), entièrement conteneurisée avec Docker et sécurisée de bout en bout par une **PKI Zero-Trust** (**1 paire de clés unique par service**, **TLS 1.3 strict** sur tous les flux TCP et **DTLS 1.2 mTLS** sur l'UDP contraint).

---

## 📐 Architecture du système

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

### Vue d'ensemble des 7 conteneurs

| Conteneur | Couche | Rôle | Port(s) | Protocole & Sécurité |
| :--- | :--- | :--- | :--- | :--- |
| **`edge-esp32`** | Layer 1 (Perception) | Simulation capteurs (MAX30205, glucose, MPU6050, SOS) + pompe à insuline | `5684/udp` *(interne)* | **CoAPS** · DTLS 1.2 mTLS |
| **`fog-gateway`** | Layer 2 (Fog) | Passerelle locale, moyenne glissante, traduction CoAPS ↔ MQTTS | `5684/udp` | **CoAPS** (DTLS 1.2) + **MQTTS** (TLS 1.3 mTLS) |
| **`mqtt-broker`** | Layer 2/3 (Mosquitto) | Broker Pub/Sub (`hospital/telemetry/#` & `hospital/commands/#`) | `8883/tcp` | **MQTTS** · TLS 1.3 strict mTLS |
| **`cloud-middleware`** | Layer 3 (Cloud) | Moteur de seuils, stockage JSON, API REST & Cloud Inspector | `5000/tcp` | **MQTTS** + **HTTPS** · TLS 1.3 strict |
| **`application-layer`** | Layer 4 (Application) | Portails Docteur/Patient, envoi commandes, publication RabbitMQ | `8080/tcp` | **HTTPS** + **AMQPS** · TLS 1.3 |
| **`amqp-broker`** | Layer 4/5 (RabbitMQ) | File fiable `hipaa_triage_queue` + console d'administration | `5671/tcp`, `15672/tcp` | **AMQPS** · TLS 1.3 mTLS + Admin HTTP |
| **`business-layer`** | Layer 5 (Business / IA) | 3 modèles ML de triage clinique, audit HIPAA, boucle *Approve & Execute* | `8081/tcp` | **AMQPS** + **HTTPS** · TLS 1.3 |

---

## 💻 Prérequis

* **OS :** Linux (recommandé pour la capture Wireshark sur `br-...`), macOS ou Windows 10/11 (avec **WSL2** et **Git Bash**).
* **Matériel :** 4 Go de RAM minimum (8 Go recommandés), 2 cœurs CPU, 5 Go d'espace disque libre.
* **Logiciels requis :**
  * [Git](https://git-scm.com/)
  * [Docker](https://docs.docker.com/get-docker/) + Docker Compose v2
  * `openssl` (préinstallé sur Linux/macOS, inclus dans Git Bash sur Windows)
* **Logiciels optionnels :** Firefox (tableaux de bord) et Wireshark (inspection réseau).
* **Ports libres sur la machine hôte :** `5684/udp`, `8883`, `5000`, `8080`, `8081`, `5671`, `15672`.

---

## 🚀 Installation et lancement rapide (1 commande)

Les clés privées et certificats ne sont pas stockés sur Git : le script `setup.sh` génère automatiquement l'Autorité de Certification locale (`certs/ca.crt`), les **7 certificats Zero-Trust individuels**, le fichier `sslkeys.log` et lance les 7 conteneurs.

```bash
git clone [https://github.com/](https://github.com/)<TON_USER>/<TON_REPO>.git
cd <TON_REPO>
./setup.sh
```

> **Note Windows :** exécuter ces commandes dans **Git Bash** ou un terminal **WSL2** avec Docker Desktop démarré.

---

## 🌐 Accès aux tableaux de bord (Firefox)

Une fois `./setup.sh` terminé, ouvre ces adresses dans la barre de recherche de ton navigateur :

| Interface | Adresse à taper | Identifiants / Remarque |
| :--- | :--- | :--- |
| **Layer 3 – Cloud Inspector** | `https://localhost:5000/` | Télémétrie brute, scores de risque et flags critiques |
| **Layer 4 – Portails Docteur & Patient** | `https://localhost:8080/` | Tableau de bord principal, simulation de pannes/urgences et commandes |
| **Layer 5 – Hospital Operations Center (IA)** | `https://localhost:8081/` | Triage ML, audit HIPAA et bouton *Approve & Execute* |
| **RabbitMQ Management (Lab)** | `http://localhost:15672/` | User : `hospital_svc` · Pass : `HospitalAmqp2026!` |

### Afficher les pages sans alerte de sécurité dans Firefox

Pour que Firefox reconnaisse automatiquement tes certificats locaux (cadenas valide sur `5000`, `8080` et `8081`) :

1. Tape **`about:preferences#privacy`** dans la barre d'adresse de Firefox.
2. Descends jusqu'à la section **Certificats** → clique sur **Afficher les certificats…**.
3. Ouvre l'onglet **Autorités** → clique sur **Importer…**.
4. Sélectionne le fichier **`certs/ca.crt`** généré dans le dossier du projet.
5. Coche **Confirmer cette autorité de certification pour identifier des sites web** → **OK**.

---

## 🛠️ Commandes utiles (Logs, IP, gestion)

### Vérifier l'état des 7 conteneurs
```bash
docker compose ps
```

### Consulter les logs
```bash
# Suivre les logs d'un service en temps réel (Ctrl+C pour quitter)
docker logs -f fog-gateway
docker logs -f cloud-middleware
docker logs -f application-layer
docker logs -f business-layer
docker logs -f edge-esp32

# Afficher les 5 dernières lignes de toutes les couches applicatives
for c in edge-esp32 fog-gateway cloud-middleware application-layer business-layer; do
  echo "=== $c ==="
  docker logs --tail 5 "$c"
done
```

### Voir les adresses IP attribuées sur `iot-net`
```bash
docker inspect -f '{{.Name}} -> {{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' $(docker compose ps -q)
```

### Redémarrer ou arrêter le système
```bash
# Redémarrer un service précis
docker compose restart fog-gateway

# Arrêter et supprimer les conteneurs et le réseau virtuel
docker compose down

# Relancer après modification du code
docker compose up -d --build
```

---

## 🔍 Inspection et déchiffrement dans Wireshark

Le système exporte automatiquement les clés de session TLS 1.3 dans `sslkeys.log` pour permettre d'observer les transactions applicatives en clair dans Wireshark.

### 1. Identifier l'interface réseau à capturer
```bash
echo "br-$(docker network ls --filter name=iot-net --format '{{.ID}}' | head -n 1)"
```

### 2. Configurer le déchiffrement TLS 1.3
1. Dans Wireshark : **Edit → Preferences → Protocols → TLS**.
2. Dans **(Pre)-Master-Secret log filename**, sélectionne le fichier `sslkeys.log` situé à la racine du projet, puis clique sur **OK**.
3. Lance la capture sur l'interface **`br-...`** obtenue à l'étape 1.
4. Pour capturer le handshake initial des connexions persistantes (MQTTS et consommateur AMQPS), exécute pendant que la capture tourne :
   ```bash
   docker compose restart fog-gateway cloud-middleware business-layer
   ```

### 3. Filtres d'affichage (Display Filters) utiles

| Objectif | Filtre Wireshark |
| :--- | :--- |
| **Toute la pile sécurisée (L1 → L5)** | `udp.port == 5684 or tcp.port in {8883, 5000, 8080, 5671, 8081}` |
| **Toutes les transactions déchiffrées** | `mqtt or amqp or (http and not tcp.port == 15672)` |
| **CoAPS / DTLS 1.2 (L1 ↔ L2)** *(reste chiffré)* | `dtls` |
| **MQTTS déchiffré (L2 ↔ Mosquitto ↔ L3)** | `mqtt` |
| **API HTTPS déchiffrée (L4 ↔ L3)** | `http and tcp.port == 5000` |
| **AMQPS déchiffré (L4 ↔ RabbitMQ ↔ L5)** | `amqp` |
| **Certificats X.509 individuels (Zero-Trust)** | `tls.handshake.certificate or dtls.handshake.certificate` |
| **Preuve zéro fuite en clair** *(avec `sslkeys.log` désactivé = 0 paquet)* | `(http or mqtt or amqp or coap) and not tcp.port == 15672` |

---

## 🔐 Vérifications de sécurité (CLI)

**Vérifier que les 7 services ont bien des identités et empreintes SHA-256 distinctes :**
```bash
for s in edge-esp32 fog-gateway mqtt-broker cloud-middleware application-layer amqp-broker business-layer; do
  echo "=== $s ==="
  openssl x509 -in "certs/services/$s/$s.crt" -noout -subject -fingerprint -sha256
done
```

**Vérifier que Mosquitto rejette TLS 1.2 et impose TLS 1.3 :**
```bash
# Doit échouer (tlsv1 alert protocol version)
openssl s_client -connect localhost:8883 -tls1_2 -CAfile certs/ca.crt \
  -cert certs/services/fog-gateway/fog-gateway.crt \
  -key certs/services/fog-gateway/fog-gateway.key </dev/null 2>&1 | grep -E "Protocol|alert|error"

# Doit réussir (Protocol: TLSv1.3)
openssl s_client -connect localhost:8883 -tls1_3 -CAfile certs/ca.crt \
  -cert certs/services/fog-gateway/fog-gateway.crt \
  -key certs/services/fog-gateway/fog-gateway.key </dev/null 2>&1 | grep -E "Protocol|Cipher|subject"
```

---

## 📁 Structure du dépôt

```text
.
├── docker-compose.yml          # Orchestration des 7 conteneurs et du réseau iot-net
├── setup.sh                    # Script d'installation 1-clic (CA, certificats, build, up)
├── generate_service_certs.sh   # Génération PKI Zero-Trust (1 clé/service + symlinks)
├── mosquitto.conf              # Configuration Mosquitto (MQTTS TLS 1.3 strict mTLS)
├── rabbitmq/rabbitmq.conf      # Configuration RabbitMQ (AMQPS TLS 1.3 mTLS)
├── layer1-perception/          # Capteurs ESP32 & client/serveur CoAPS/DTLS
├── layer2-fog-gateway/         # Passerelle Fog (CoAPS <-> MQTTS)
├── layer3-cloud-middleware/    # Stockage Cloud, moteur de seuils & Inspector HTTPS
├── layer4-application/         # Portails Docteur/Patient & producteur AMQPS
└── layer5-business/            # Consommateur AMQPS, 3 modèles ML & Ops Center
```

---

## 🩺 Dépannage rapide

* **Erreur `PermissionError` ou `IsADirectoryError` sur `sslkeys.log` :** supprimer le dossier `sslkeys.log` créé par erreur et relancer `./setup.sh`.
* **Erreur `port is already allocated` :** un service local occupe déjà l'un des ports (`5000`, `8080`, `8081`, `8883`, `5671`, `15672` ou `5684/udp`). Arrête le processus concerné ou modifie le port hôte dans `docker-compose.yml`.
* **Wireshark ne liste aucune interface sur Linux :** lancer `sudo wireshark` ou ajouter l'utilisateur au groupe `wireshark` (`sudo usermod -aG wireshark $USER` puis redémarrer la session).
