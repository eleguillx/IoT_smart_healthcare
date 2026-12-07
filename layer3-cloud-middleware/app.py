from flask import Flask, request, jsonify, Response
from flask_cors import CORS
import paho.mqtt.client as mqtt
import ssl
import os
import json
import time
import threading
from collections import deque

app = Flask(__name__)
CORS(app)

MQTT_BROKER = "mqtt-broker"
MQTT_PORT = 8883
MQTT_TELEMETRY_TOPIC = "hospital/telemetry/#"
MQTT_COMMAND_PREFIX = "hospital/commands"
CLOUD_DB_FILE = "cloud_storage.json"

CA_CERT = "/app/certs/ca.crt"
SERVER_CERT = "/app/certs/server.crt"
SERVER_KEY = "/app/certs/server.key"
CLIENT_CERT = "/app/certs/client.crt"
CLIENT_KEY = "/app/certs/client.key"

lock = threading.Lock()
patients_cloud = {}
mqtt_messages_count = 0
mqtt_commands_count = 0
mqtt_client = mqtt.Client()


def analyze_ml_and_thresholds(data):
    """Unique moteur de détection par seuils déterministes (Layer 3)."""
    t = data["sensor_max30205_temp_c"]
    g = data["glucose_mg_dl"]
    fall = data.get("fall_detected", False)
    sos = data.get("sos", False)
    bat = data.get("battery_pct", 100)

    flags = []
    if sos: flags.append("SOS_EMERGENCY")
    if g <= 70: flags.append("HYPOGLYCEMIA")
    elif g > 180: flags.append("HYPERGLYCEMIA")
    if t >= 39.0: flags.append("HIGH_FEVER")
    elif t >= 38.0: flags.append("FEVER")
    if fall: flags.append("FALL_DETECTED")
    if bat < 15: flags.append("LOW_BATTERY")

    critical_set = {"HYPOGLYCEMIA", "HIGH_FEVER", "FALL_DETECTED", "SOS_EMERGENCY"}
    if any(f in critical_set for f in flags):
        risk = "CRITICAL"
        score = 92
    elif flags:
        risk = "HIGH"
        score = 68
    else:
        risk = "NORMAL"
        score = 12

    return risk, score, flags


def format_action_label(action, body, current_patient=None):
    """Normalise le libellé métier journalisé et transmis à la Layer 5."""
    pump = (current_patient or {}).get("pump", {"units": 40, "rate": "Low"})
    if action == "ADMINISTER_DOSE":
        units = int(body.get("units", pump.get("units", 40)))
        rate = str(pump.get("rate", "Low")).upper()
        return f"ADMINISTER_INSULIN_{units}U_RATE_{rate}"
    mapping = {
        "TOGGLE_SOS": "TOGGLE_SOS",
        "ACK_SOS": "SOS_ACKNOWLEDGED",
        "TOGGLE_OVERRIDE": "TOGGLE_MANUAL_OVERRIDE",
        "PUMP_INACTIVE": "PUMP_DOSING_COMPLETED",
        "SUSPEND_PUMP": "PUMP_SUSPENDED_EMERGENCY",
        "SIMULATE_FALL": "EMERGENCY_FALL_DETECTED_MPU6050",
        "CLEAR_FALL": "FALL_CLEARED",
        "SIMULATE_FEVER": "CRITICAL_FEVER_SPIKE_39.4C",
        "CLEAR_FEVER": "FEVER_RESOLVED",
        "RESET_ALL": "SYSTEM_RESET_TO_BASELINE"
    }
    return mapping.get(action, action)


def on_mqtt_connect(client, userdata, flags, rc):
    if rc == 0:
        client.subscribe(MQTT_TELEMETRY_TOPIC, qos=1)
        print(f"[Layer 3 - Cloud] Abonné au flux MQTT mTLS 1.3 ({MQTT_TELEMETRY_TOPIC})")


def on_mqtt_message(client, userdata, msg):
    global mqtt_messages_count
    try:
        raw = json.loads(msg.payload.decode("utf-8"))
        pid = raw["patient_id"]
        risk, score, flags = analyze_ml_and_thresholds(raw)

        record = {
            **raw,
            "sos": bool(raw.get("sos", False)),
            "pump": raw.get("pump", {"units": 40, "mode": "Inactive", "override": False, "rate": "Low"}),
            "cloud_received_at": time.strftime("%H:%M:%S"),
            "ml_risk_level": risk,
            "ml_risk_score": score,
            "critical_flags": flags
        }

        with lock:
            mqtt_messages_count += 1
            if pid not in patients_cloud:
                hist_t = [raw["sensor_max30205_temp_c"]] * 25
                hist_g = [raw["glucose_mg_dl"]] * 25
                patients_cloud[pid] = {
                    "latest": record,
                    "history": deque([record] * 25, maxlen=25),
                    "hist_t": deque(hist_t, maxlen=25),
                    "hist_g": deque(hist_g, maxlen=25)
                }
            else:
                patients_cloud[pid]["latest"] = record
                patients_cloud[pid]["history"].append(record)
                patients_cloud[pid]["hist_t"].append(raw["sensor_max30205_temp_c"])
                patients_cloud[pid]["hist_g"].append(raw["glucose_mg_dl"])

            if mqtt_messages_count % 10 == 0:
                snapshot = {k: v["latest"] for k, v in patients_cloud.items()}
                with open(CLOUD_DB_FILE, "w", encoding="utf-8") as f:
                    json.dump(snapshot, f, indent=2)

    except Exception as e:
        print(f"[Layer 3 Erreur MQTT] {e}")


def start_mqtt_subscriber():
    # PROTOCOL_TLS_CLIENT active automatiquement CERT_REQUIRED et check_hostname (SAN strict)
    mqtt_ssl_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    mqtt_ssl_ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    mqtt_ssl_ctx.load_verify_locations(cafile=CA_CERT)
    mqtt_ssl_ctx.load_cert_chain(certfile=CLIENT_CERT, keyfile=CLIENT_KEY)

    if os.environ.get("SSLKEYLOGFILE"):
        mqtt_ssl_ctx.keylog_filename = os.environ["SSLKEYLOGFILE"]

    mqtt_client.tls_set_context(mqtt_ssl_ctx)
    mqtt_client.on_connect = on_mqtt_connect
    mqtt_client.on_message = on_mqtt_message

    while True:
        try:
            mqtt_client.connect(MQTT_BROKER, MQTT_PORT, 60)
            mqtt_client.loop_forever()
        except Exception as e:
            print(f"[Layer 3 Attente MQTT] {e}")
            time.sleep(2)


@app.route("/api/cloud-data", methods=["GET"])
def get_cloud_data():
    """Endpoint HTTPS interrogé par la Layer 4 (Uplink)."""
    with lock:
        all_patients = []
        for pid, pdata in sorted(patients_cloud.items()):
            lat = pdata["latest"]
            all_patients.append({
                **lat,
                "hist_t": list(pdata["hist_t"]),
                "hist_g": list(pdata["hist_g"])
            })
        pid_req = request.args.get("patient_id", "PATIENT_001")
        target = patients_cloud.get(pid_req)
        return jsonify({
            "total_mqtt_messages": mqtt_messages_count,
            "total_mqtt_commands": mqtt_commands_count,
            "latest": target["latest"] if target else None,
            "patients": all_patients
        }), 200


@app.route("/api/command", methods=["POST"])
def dispatch_command_mqtt():
    """Reçoit une commande HTTPS de la Layer 4 et la publie en MQTT mTLS 1.3 vers la Layer 2 (Downlink)."""
    global mqtt_commands_count
    body = request.get_json() or {}
    pid_num = int(body.get("patient_id_num", 1))
    action = str(body.get("action", "")).strip()

    with lock:
        target_latest = next(
            (v["latest"] for v in patients_cloud.values() if v["latest"].get("id") == pid_num),
            None
        )
        mqtt_commands_count += 1

    pid_str = target_latest["patient_id"] if target_latest else f"PATIENT_{pid_num:03d}"
    action_label = format_action_label(action, body, target_latest)
    topic = f"{MQTT_COMMAND_PREFIX}/{pid_str}"

    cmd_payload = {
        "patient_id_num": pid_num,
        "patient_id": pid_str,
        "action": action,
        "units": body.get("units"),
        "doctor": body.get("doctor", "Clinician"),
        "source_app": body.get("source_app", "Layer 4"),
        "cloud_dispatched_at": time.strftime("%H:%M:%S")
    }
    mqtt_client.publish(topic, json.dumps(cmd_payload), qos=1)
    print(f"[Layer 3 -> Layer 2 (MQTT mTLS 1.3 Command)] {topic} -> {action_label}")

    return jsonify({
        "status": "published_mqtt_command",
        "topic": topic,
        "action_label": action_label
    }), 200


@app.route("/", methods=["GET"])
def cloud_inspector_ui():
    """Interface visuelle HTTPS permettant d'inspecter en direct le Cloud (Layer 3)."""
    html = """<!DOCTYPE html>
    <html><head><meta charset="utf-8"><title>Layer 3 - Cloud Inspector</title>
    <style>
      body{font-family:system-ui,sans-serif;background:#0b1528;color:#e2e8f0;padding:20px;margin:0}
      h1{color:#38bdf8;margin-top:0} .box{background:#16243d;border:1px solid #2d436b;border-radius:10px;padding:16px;margin-bottom:16px}
      table{width:100%;border-collapse:collapse} th,td{padding:10px;text-align:left;border-bottom:1px solid #2d436b}
      .CRITICAL{color:#f87171;font-weight:bold} .HIGH{color:#fbbf24;font-weight:bold} .NORMAL{color:#4ade80;font-weight:bold}
      code{background:#070e1b;padding:3px 6px;border-radius:4px;color:#7dd3fc}
    </style></head><body>
    <h1>☁️ Layer 3 – Cloud Storage & Threshold Engine Inspector (HTTPS)</h1>
    <div class="box">
      <b>Uplink :</b> <code>MQTT mTLS 1.3 (hospital/telemetry/#)</code> |
      <b>Downlink :</b> <code>MQTT mTLS 1.3 (hospital/commands/#)</code> |
      <b>API L4 :</b> <code>HTTPS TLS 1.3 (:5000)</code> |
      <b>Télémétrie reçue :</b> <span id="cnt">0</span> |
      <b>Commandes publiées :</b> <span id="cmd">0</span>
    </div>
    <div class="box"><table><thead><tr><th>ID</th><th>Patient</th><th>Ward/Bed</th><th>Temp (MAX30205)</th><th>Moy. Fog (L2)</th><th>Glucose</th><th>Pompe / SOS</th><th>Batterie</th><th>Risque L3</th><th>Flags Critiques</th></tr></thead><tbody id="tb"></tbody></table></div>
    <script>
      async function load(){
        const r = await fetch('/api/cloud-data'); const d = await r.json();
        document.getElementById('cnt').textContent = d.total_mqtt_messages;
        document.getElementById('cmd').textContent = d.total_mqtt_commands || 0;
        document.getElementById('tb').innerHTML = d.patients.map(p => {
          const pumpTxt = p.pump ? `${p.pump.mode} (${p.pump.rate})` : 'Inactive';
          const sosTxt = p.sos ? ' · <span class="CRITICAL">SOS</span>' : '';
          return `
          <tr><td><code>${p.patient_id}</code></td><td><b>${p.name}</b></td><td>${p.ward} · Bed ${p.bed}</td>
          <td>${p.sensor_max30205_temp_c} °C</td><td>${p.fog_rolling_avg_temp_c} °C</td><td>${p.glucose_mg_dl} mg/dL</td>
          <td>${pumpTxt}${sosTxt}</td><td>${p.battery_pct}%</td><td class="${p.ml_risk_level}">${p.ml_risk_level} (${p.ml_risk_score}/100)</td>
          <td>${(p.critical_flags||[]).join(', ') || '✔ Aucun'}</td></tr>`;
        }).join('');
      }
      setInterval(load, 1500); load();
    </script></body></html>"""
    return Response(html, mimetype="text/html")


if __name__ == "__main__":
    threading.Thread(target=start_mqtt_subscriber, daemon=True).start()

    server_ssl_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_ssl_ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    server_ssl_ctx.load_cert_chain(certfile=SERVER_CERT, keyfile=SERVER_KEY)

    if os.environ.get("SSLKEYLOGFILE"):
        server_ssl_ctx.keylog_filename = os.environ["SSLKEYLOGFILE"]

    print("[Layer 3 - Cloud] Serveur HTTPS TLS 1.3 démarré sur https://0.0.0.0:5000")
    app.run(host="0.0.0.0", port=5000, ssl_context=server_ssl_ctx)
