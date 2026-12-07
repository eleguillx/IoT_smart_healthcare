import copy
import json
import time
import uuid
import random
import threading
import subprocess

FOG_COAPS_URL = "coaps://fog-gateway:5684/telemetry"
LOCAL_COAP_CMD_URL = "coap://127.0.0.1:5683/command"

CA_CERT = "/app/certs/ca.crt"
SERVER_PEM = "/app/certs/server.pem"
CLIENT_PEM = "/app/certs/client.pem"

with open("dummy_patients.json", "r", encoding="utf-8") as f:
    INITIAL_PATIENTS = json.load(f)


def init_patients():
    pts = copy.deepcopy(INITIAL_PATIENTS)
    for p in pts:
        p.setdefault("sos", False)
        p["pump"] = {
            "units": 40,
            "mode": "Inactive",
            "override": False,
            "rate": "Low"
        }
    return pts


lock = threading.Lock()
PATIENTS = init_patients()
BOOT_ID = uuid.uuid4().hex[:8]
seq = 1


def start_local_coap_dtls_server():
    """Démarre coap-server-openssl en DTLS mTLS (port 5684/udp) pour recevoir les commandes de L2."""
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
    print("[Layer 1 - ESP32] Serveur CoAP/DTLS mTLS démarré (udp/5684 -> /command)")
    time.sleep(0.5)
    return proc


def coaps_put_json(url, payload_dict):
    """Envoie un JSON chiffré en CoAP sur DTLS mTLS via coap-client-openssl."""
    payload_bytes = json.dumps(payload_dict).encode("utf-8")
    cmd = [
        "coap-client-openssl",
        "-m", "put",
        "-C", CA_CERT,
        "-c", CLIENT_PEM,
        "-B", "3",
        "-v", "2",
        "-f", "-",
        url
    ]
    return subprocess.run(cmd, input=payload_bytes, capture_output=True, timeout=5)


def publish_cycle(apply_drift=True):
    """Assemble et envoie les mesures actuelles des capteurs vers la Layer 2 en CoAPS/DTLS."""
    global seq
    with lock:
        batch = []
        for p in PATIENTS:
            if apply_drift:
                p["t"] = round(max(35.8, min(40.5, p["t"] + random.uniform(-0.04, 0.04))), 2)
                p["g"] = round(max(40, min(250, p["g"] + random.uniform(-1.5, 1.5))), 1)
                p["b"] = max(5, round(p["b"] - 0.02, 1))

            batch.append({
                "sequence": seq,
                "id": p["id"],
                "patient_id": p["pid"],
                "name": p["name"],
                "short": p["short"],
                "ward": p["ward"],
                "bed": p["bed"],
                "sensor_max30205_temp_c": round(float(p["t"]), 2),
                "glucose_mg_dl": round(float(p["g"])),
                "fall_detected": bool(p["fall"]),
                "sos": bool(p["sos"]),
                "battery_pct": round(float(p["b"])),
                "pump_equipped": p.get("pump_equipped", True),
                "pump": dict(p["pump"]),
                "timestamp_edge": time.time()
            })
        current_seq = seq
        seq += 1

    payload = {
        "msg_id": f"{BOOT_ID}-{current_seq}",
        "seq": current_seq,
        "readings": batch
    }

    try:
        res = coaps_put_json(FOG_COAPS_URL, payload)
        tag = "Cycle" if apply_drift else "Actuator Sync"
        if res.returncode == 0:
            print(f"[Layer 1 -> Layer 2 (CoAPS/DTLS mTLS)] {tag} #{current_seq} transmis ({len(batch)} patients)")
        else:
            err = res.stderr.decode("utf-8", errors="ignore").strip()
            print(f"[Layer 1 Erreur CoAPS/DTLS] code={res.returncode} {err}")
    except Exception as e:
        print(f"[Layer 1 Attente Fog CoAPS Gateway] {e}")


def apply_actuator_command(pid_num, action, body):
    """Exécute la commande reçue de la Layer 2 sur le capteur/actionneur ESP32 simulé."""
    global PATIENTS
    with lock:
        if action == "RESET_ALL":
            PATIENTS = init_patients()
            return "SYSTEM_RESET_TO_BASELINE"

        p = next((x for x in PATIENTS if x["id"] == pid_num), None)
        if not p:
            return action

        if action == "TOGGLE_SOS":
            p["sos"] = not p["sos"]
            return f"SOS_{'TRIGGERED' if p['sos'] else 'ACKNOWLEDGED'}"
        elif action == "ACK_SOS":
            p["sos"] = False
            return "SOS_ACKNOWLEDGED"
        elif action == "TOGGLE_OVERRIDE":
            p["pump"]["override"] = not p["pump"]["override"]
            return f"MANUAL_OVERRIDE_{'ON' if p['pump']['override'] else 'OFF'}"
        elif action.startswith("SET_RATE_"):
            rate = "High" if "HIGH" in action.upper() else "Low"
            p["pump"]["rate"] = rate
            return f"PUMP_RATE_SET_{rate.upper()}"
        elif action.startswith("SET_UNITS_"):
            try:
                p["pump"]["units"] = int(action.split("_")[-1])
            except ValueError:
                pass
            return f"PUMP_UNITS_SET_{p['pump']['units']}U"
        elif action == "ADMINISTER_DOSE":
            units = int(body.get("units", p["pump"]["units"]))
            p["pump"]["units"] = units
            p["pump"]["mode"] = "Dosing"
            drop = 18 if p["pump"]["rate"] == "High" else 10
            p["g"] = round(max(40.0, float(p["g"]) - drop), 1)
            return f"ADMINISTER_INSULIN_{units}U_RATE_{p['pump']['rate'].upper()}"
        elif action == "PUMP_INACTIVE":
            p["pump"]["mode"] = "Inactive"
            return "PUMP_DOSING_COMPLETED"
        elif action == "SUSPEND_PUMP":
            p["pump"]["mode"] = "Inactive"
            p["pump"]["override"] = False
            p["g"] = round(min(250.0, float(p["g"]) + 15.0), 1)
            return "PUMP_SUSPENDED_EMERGENCY"
        elif action == "SIMULATE_FALL":
            p["fall"] = True
            return "EMERGENCY_FALL_DETECTED_MPU6050"
        elif action == "CLEAR_FALL":
            p["fall"] = False
            return "FALL_CLEARED"
        elif action == "SIMULATE_FEVER":
            p["t"] = 39.4
            return "CRITICAL_FEVER_SPIKE_39.4C"
        elif action == "CLEAR_FEVER":
            p["t"] = 37.0
            return "FEVER_RESOLVED"

        return action


def command_listener_loop():
    """Surveille localement la ressource /command alimentée en DTLS par la Layer 2."""
    last_cmd_id = None
    while True:
        try:
            res = subprocess.run(
                ["coap-client-openssl", "-m", "get", "-B", "2", "-v", "0", LOCAL_COAP_CMD_URL],
                capture_output=True,
                timeout=3
            )
            raw = res.stdout.strip()
            if res.returncode == 0 and raw.startswith(b"{"):
                body = json.loads(raw.decode("utf-8"))
                cmd_id = body.get("cmd_id")
                if cmd_id and cmd_id != last_cmd_id:
                    last_cmd_id = cmd_id
                    pid_num = int(body.get("patient_id_num", 1))
                    action = str(body.get("action", "")).strip()
                    action_label = apply_actuator_command(pid_num, action, body)
                    print(f"[Layer 1 <- Layer 2 (CoAPS/DTLS Command)] Patient #{pid_num} -> {action_label}")
                    # Propage immédiatement le nouvel état vers L2 -> MQTT mTLS -> L3
                    publish_cycle(apply_drift=False)
        except Exception:
            pass
        time.sleep(0.15)


if __name__ == "__main__":
    print("[Layer 1 - ESP32] Démarrage de l'acquisition CoAPS/DTLS à partir de dummy_patients.json...")
    start_local_coap_dtls_server()
    threading.Thread(target=command_listener_loop, daemon=True).start()
    while True:
        publish_cycle(apply_drift=True)
        time.sleep(2.5)
