import paho.mqtt.client as mqtt
import ssl
import json
import time
import threading
import subprocess
from collections import deque
import os

MQTT_BROKER = "mqtt-broker"
MQTT_PORT = 8883
MQTT_TELEMETRY_PREFIX = "hospital/telemetry"
MQTT_COMMAND_TOPIC = "hospital/commands/#"

EDGE_COAPS_CMD_URL = "coaps://edge-esp32:5684/command"
LOCAL_COAP_TELEMETRY_URL = "coap://127.0.0.1:5683/telemetry"

CA_CERT = "/app/certs/ca.crt"
SERVER_PEM = "/app/certs/server.pem"
CLIENT_CERT = "/app/certs/client.crt"
CLIENT_KEY = "/app/certs/client.key"
CLIENT_PEM = "/app/certs/client.pem"

temp_windows = {}
mqtt_client = mqtt.Client()


def start_local_coap_dtls_server():
    """Démarre coap-server-openssl en DTLS mTLS (port 5684/udp) pour recevoir la télémétrie de L1."""
    cmd = [
        "coap-server-openssl",
        "-A", "0.0.0.0",
        "-p", "5683",
        "-C", CA_CERT,
        "-c", SERVER_PEM,
        "-d", "10",
        "-v", "2"
    ]
    proc = subprocess.Popen(cmd)
    print("[Layer 2 - Fog Gateway] CoAP/DTLS mTLS server started (udp/5684 -> /telemetry)")
    time.sleep(0.5)
    return proc


def forward_command_to_edge(payload_bytes, topic):
    """Relaie une commande MQTT mTLS (Layer 3) vers l'ESP32 (Layer 1) en CoAP sur DTLS mTLS."""
    try:
        cmd_obj = json.loads(payload_bytes.decode("utf-8"))
        cmd_obj["cmd_id"] = str(time.time_ns())
        enriched_bytes = json.dumps(cmd_obj).encode("utf-8")

        res = subprocess.run(
            [
                "coap-client-openssl",
                "-m", "put",
                "-C", CA_CERT,
                "-c", CLIENT_PEM,
                "-B", "3",
                "-v", "2",
                "-f", "-",
                EDGE_COAPS_CMD_URL
            ],
            input=enriched_bytes,
            capture_output=True,
            timeout=5
        )
        if res.returncode == 0:
            print(f"[Layer 2 -> Layer 1 (CoAPS/DTLS Command)] {topic} successfully relayed")
        else:
            err = res.stderr.decode("utf-8", errors="ignore").strip()
            print(f"[Layer 2 CoAPS Relay Error L1] code={res.returncode} {err}")
    except Exception as e:
        print(f"[Layer 2 Relay Command Error L1] {e}")


def on_mqtt_connect(client, userdata, flags, rc):
    if rc == 0:
        client.subscribe(MQTT_COMMAND_TOPIC, qos=1)
        print(f"[Layer 2 - Fog Gateway] Subscribed to MQTT mTLS commands ({MQTT_COMMAND_TOPIC})")


def on_mqtt_message(client, userdata, msg):
    print(f"[Layer 2 <- Layer 3 (MQTT mTLS Command)] Received on {msg.topic}")
    threading.Thread(
        target=forward_command_to_edge,
        args=(msg.payload, msg.topic),
        daemon=True
    ).start()


def connect_mqtt():
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.load_verify_locations(cafile=CA_CERT)
    ctx.load_cert_chain(certfile=CLIENT_CERT, keyfile=CLIENT_KEY)

    if "SSLKEYLOGFILE" in os.environ:
        ctx.keylog_filename = os.environ["SSLKEYLOGFILE"]

    mqtt_client.tls_set_context(ctx)
    mqtt_client.on_connect = on_mqtt_connect
    mqtt_client.on_message = on_mqtt_message

    while True:
        try:
            mqtt_client.connect(MQTT_BROKER, MQTT_PORT, 60)
            print("[Layer 2 - Fog Gateway] Connected to the mTLS 1.3 MQTT broker (Port 8883)")
            mqtt_client.loop_start()
            break
        except Exception as e:
            print(f"[Layer 2 MQTT Broker Awaiting Connection] {e}")
            time.sleep(2)


def process_telemetry_batch(payload):
    """Applique la moyenne glissante Fog (5 points) et publie chaque patient en MQTT mTLS."""
    readings = payload.get("readings", [])
    for item in readings:
        pid = item["patient_id"]
        if pid not in temp_windows:
            temp_windows[pid] = deque(maxlen=5)
        temp_windows[pid].append(item["sensor_max30205_temp_c"])
        fog_avg = round(sum(temp_windows[pid]) / len(temp_windows[pid]), 2)

        enriched = {
            **item,
            "gateway_id": "Hospital_Gateway_Router_01",
            "fog_rolling_avg_temp_c": fog_avg,
            "fog_timestamp": time.time()
        }
        topic = f"{MQTT_TELEMETRY_PREFIX}/{pid}"
        mqtt_client.publish(topic, json.dumps(enriched), qos=1)

    print(f"[Layer 2 -> Layer 3 (MQTT mTLS 1.3)] {len(readings)} published packets (via CoAPS/DTLS)")


def coap_telemetry_ingest_loop():
    """Surveille localement /telemetry alimenté par L1 en DTLS mTLS."""
    last_msg_id = None
    while True:
        try:
            res = subprocess.run(
                ["coap-client-openssl", "-m", "get", "-B", "2", "-v", "0", LOCAL_COAP_TELEMETRY_URL],
                capture_output=True,
                timeout=3
            )
            raw = res.stdout.strip()
            if res.returncode == 0 and raw.startswith(b"{"):
                payload = json.loads(raw.decode("utf-8"))
                msg_id = payload.get("msg_id")
                if msg_id and msg_id != last_msg_id:
                    last_msg_id = msg_id
                    process_telemetry_batch(payload)
        except Exception:
            pass
        time.sleep(0.15)


if __name__ == "__main__":
    start_local_coap_dtls_server()
    connect_mqtt()
    coap_telemetry_ingest_loop()
