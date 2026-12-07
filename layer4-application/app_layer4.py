import os
import ssl
from flask import Flask, send_from_directory, request, jsonify
from flask_cors import CORS
import requests
import pika
import json
import time
import threading

app = Flask(__name__, static_folder="dashboard", static_url_path="")
CORS(app)

# --- Configuration réseau & sécurité (HTTPS + AMQPS mTLS) ---
LAYER3_CLOUD_HTTPS_URL = "https://cloud-middleware:5000/api/cloud-data"
LAYER3_COMMAND_URL = "https://cloud-middleware:5000/api/command"

AMQP_HOST = os.getenv("AMQP_HOST", "amqp-broker")
AMQP_PORT = int(os.getenv("AMQP_PORT", "5671"))
AMQP_USER = os.getenv("AMQP_USER", "hospital_svc")
AMQP_PASS = os.getenv("AMQP_PASS", "HospitalAmqp2026!")
AMQP_QUEUE = "hipaa_triage_queue"

CA_CERT = "/app/certs/ca.crt"
SERVER_CERT = "/app/certs/server.crt"
SERVER_KEY = "/app/certs/server.key"
CLIENT_CERT = "/app/certs/client.crt"
CLIENT_KEY = "/app/certs/client.key"

event_log = [
    f"{time.strftime('%H:%M:%S')} · System started – Layer 4 connected to Layer 3 HTTPS & Layer 5 AMQPS mTLS"
]


def add_log(msg):
    event_log.insert(0, f"{time.strftime('%H:%M:%S')} · {msg}")
    del event_log[30:]


def create_amqp_connection():
    """Ouvre une session AMQPS (TLS 1.2+ mutuel) vers RabbitMQ :5671."""
    ctx = ssl.create_default_context(cafile=CA_CERT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.load_cert_chain(certfile=CLIENT_CERT, keyfile=CLIENT_KEY)

    creds = pika.PlainCredentials(AMQP_USER, AMQP_PASS)
    params = pika.ConnectionParameters(
        host=AMQP_HOST,
        port=AMQP_PORT,
        credentials=creds,
        ssl_options=pika.SSLOptions(ctx, server_hostname=AMQP_HOST),
        connection_attempts=2,
        retry_delay=1
    )
    return pika.BlockingConnection(params)


def publish_amqp(payload):
    try:
        conn = create_amqp_connection()
        ch = conn.channel()
        ch.queue_declare(queue=AMQP_QUEUE, durable=True)
        ch.basic_publish(
            exchange="",
            routing_key=AMQP_QUEUE,
            body=json.dumps(payload),
            properties=pika.BasicProperties(delivery_mode=2)
        )
        conn.close()
        return True
    except Exception as e:
        print(f"[Layer 4 Erreur AMQPS] {e}")
        return False


def fetch_patients_from_cloud():
    """Lecture pure depuis la Layer 3 (Cloud HTTPS) : aucun calcul ni surcharge en Layer 4."""
    try:
        resp = requests.get(
            LAYER3_CLOUD_HTTPS_URL,
            verify=CA_CERT,
            cert=(CLIENT_CERT, CLIENT_KEY),
            timeout=3
        )
        cloud_patients = resp.json().get("patients", [])
    except Exception as e:
        print(f"[Layer 4 -> Layer 3 HTTPS Fetch Error] {e}")
        cloud_patients = []

    formatted = []
    for cp in cloud_patients:
        pump_state = dict(cp.get("pump", {"units": 40, "mode": "Inactive", "override": False, "rate": "Low"}))
        if pump_state["mode"] == "Dosing":
            pump_state["display"] = f"Dosing ({pump_state['units']}U · {pump_state['rate']})"
        elif pump_state["override"]:
            pump_state["display"] = f"Override ON ({pump_state['rate']})"
        else:
            pump_state["display"] = f"Inactive ({pump_state['rate']})"

        temp = float(cp["sensor_max30205_temp_c"])
        gluc = float(cp["glucose_mg_dl"])

        formatted.append({
            "id": cp["id"],
            "patient_id": cp["patient_id"],
            "name": cp["name"],
            "short": cp["short"],
            "ward": cp["ward"],
            "bed": cp["bed"],
            "t": round(temp, 2),
            "g": round(gluc),
            "fall": bool(cp.get("fall_detected", False)),
            "sos": bool(cp.get("sos", False)),
            "b": int(cp.get("battery_pct", 85)),
            "hist": {
                "t": list(cp.get("hist_t", [temp] * 25)),
                "g": list(cp.get("hist_g", [gluc] * 25))
            },
            "pump": pump_state,
            "ml_risk_level": cp.get("ml_risk_level", "NORMAL"),
            "ml_risk_score": cp.get("ml_risk_score", 12),
            "critical_flags": cp.get("critical_flags", [])
        })
    return formatted


def background_amqp_telemetry_sync():
    """Relaie périodiquement l'état consolidé par la Layer 3 vers la Layer 5 via AMQPS."""
    while True:
        time.sleep(2.5)
        pts = fetch_patients_from_cloud()
        if pts:
            publish_amqp({
                "msg_type": "TELEMETRY_SYNC",
                "timestamp": time.strftime("%H:%M:%S"),
                "patients": pts
            })


@app.route("/")
def index():
    return send_from_directory(os.path.join(app.static_folder, "doctor"), "index.html")


@app.route("/<path:filename>")
def serve_static_files(filename):
    target = os.path.join(app.static_folder, filename)
    if os.path.isdir(target):
        return send_from_directory(target, "index.html")
    return send_from_directory(app.static_folder, filename)


@app.route("/api/dashboard-data", methods=["GET"])
def get_dashboard_data():
    pts = fetch_patients_from_cloud()
    return jsonify({
        "patients": pts,
        "log": event_log
    }), 200


@app.route("/api/decision", methods=["POST"])
def trigger_medical_decision():
    """Envoie la commande à la Layer 3 en HTTPS (-> MQTT TLS -> L2 -> L1), puis notifie la Layer 5 via AMQPS."""
    body = request.get_json() or {}
    pid_num = int(body.get("patient_id_num", 1))
    action = str(body.get("action", "")).strip()
    actor = body.get("doctor", "Clinician")
    source_app = body.get("source_app", "Doctor Dashboard")

    action_label = action
    try:
        r = requests.post(
            LAYER3_COMMAND_URL,
            json=body,
            verify=CA_CERT,
            cert=(CLIENT_CERT, CLIENT_KEY),
            timeout=3
        )
        if r.ok:
            action_label = r.json().get("action_label", action)
    except Exception as e:
        print(f"[Layer 4 -> Layer 3 HTTPS Command Error] {e}")

    # Laisse 500 ms à l'aller-retour complet : L3 -> MQTT TLS -> L2 -> L1 -> L2 -> MQTT TLS -> L3
    time.sleep(0.5)

    pts = fetch_patients_from_cloud()
    target_p = next((x for x in pts if x["id"] == pid_num), None)
    p_short = target_p["short"] if target_p else f"PT_{pid_num}"

    add_log(f"{p_short} : {action_label} ({actor})")

    amqp_event = {
        "msg_type": "DECISION_EVENT",
        "event_id": f"DEC-{int(time.time() * 1000)}",
        "patient_id_num": pid_num,
        "patient_id": target_p["patient_id"] if target_p else f"PATIENT_00{pid_num}",
        "patient_name": target_p["name"] if target_p else p_short,
        "ward": target_p["ward"] if target_p else "4C",
        "bed": target_p["bed"] if target_p else 402,
        "source_app": source_app,
        "doctor_action": action_label,
        "validated_by": actor,
        "timestamp": time.strftime("%H:%M:%S"),
        "patients": pts
    }
    amqp_ok = publish_amqp(amqp_event)

    return jsonify({
        "status": "sent_over_amqps" if amqp_ok else "amqps_error",
        "action": action_label,
        "patients": pts,
        "log": event_log
    }), 200


if __name__ == "__main__":
    threading.Thread(target=background_amqp_telemetry_sync, daemon=True).start()

    server_ssl_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_ssl_ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    server_ssl_ctx.load_cert_chain(certfile=SERVER_CERT, keyfile=SERVER_KEY)

    print("[Layer 4 - Application] Serveur HTTPS démarré sur https://0.0.0.0:8080")
    app.run(host="0.0.0.0", port=8080, ssl_context=server_ssl_ctx)
