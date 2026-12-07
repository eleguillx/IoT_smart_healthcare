import os
import ssl
import pika
import json
import time
import hashlib
import threading
from collections import deque
import requests
import joblib
import numpy as np
from flask import Flask, send_from_directory, request, jsonify
from flask_cors import CORS

app = Flask(__name__, static_folder="layer5", static_url_path="")
CORS(app)

# --- Configuration réseau & sécurité (AMQPS mTLS + HTTPS) ---
AMQP_HOST = os.getenv("AMQP_HOST", "amqp-broker")
AMQP_PORT = int(os.getenv("AMQP_PORT", "5671"))
AMQP_USER = os.getenv("AMQP_USER", "hospital_svc")
AMQP_PASS = os.getenv("AMQP_PASS", "HospitalAmqp2026!")
AMQP_QUEUE = "hipaa_triage_queue"

LAYER4_DECISION_URL = os.getenv(
    "LAYER4_DECISION_URL",
    "https://application-layer:8080/api/decision"
)

CA_CERT = "/app/certs/ca.crt"
SERVER_CERT = "/app/certs/server.crt"
SERVER_KEY = "/app/certs/server.key"
CLIENT_CERT = "/app/certs/client.crt"
CLIENT_KEY = "/app/certs/client.key"

WARDS = ["4A", "4B", "4C", "4D"]

# Chargement des 3 modèles ML entraînés lors du build Docker
MODEL_BUNDLE = joblib.load("clinical_risk_model.joblib")
RISK_CLF = MODEL_BUNDLE["risk_clf"]
VITALS_REG = MODEL_BUNDLE["vitals_reg"]
STOCK_REG = MODEL_BUNDLE["stock_reg"]
AI_META = MODEL_BUNDLE["meta"]

RISK_CLASSES = {0: "NORMAL", 1: "WATCH", 2: "CRITICAL"}
L3_RISK_MAP = {"NORMAL": 0.0, "HIGH": 1.0, "CRITICAL": 2.0}

print(
    f"[Layer 5 - AI] 3 modèles chargés | Clf Acc: {AI_META['test_accuracy_pct']}% | "
    f"Vitals +15m R²: {AI_META['vitals_r2']} | Stock Ops R²: {AI_META['stock_r2']}"
)

# Mémoire courte côté Layer 5 pour calculer les tendances réelles (incluant actions L4)
l5_hist = {}

state = {
    "total": 0,
    "seq": 0,
    "inv": 82,
    "hipaa_verified_count": 0,
    "messages": [],
    "patients": [],
    "hospital_ops": {
        "stockout_hours": 24.0,
        "stock_status": "STABLE",
        "stock_advice": "Standard pharmacy schedule",
        "wards_saturation": {},
        "staffing_advice": "Staffing balanced across all wards",
        "predicted_critical_15m": 0
    }
}


def create_amqp_connection():
    """Établit une connexion AMQPS (TLS 1.2+ mutuel) vers RabbitMQ sur le port 5671."""
    ctx = ssl.create_default_context(cafile=CA_CERT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.load_cert_chain(certfile=CLIENT_CERT, keyfile=CLIENT_KEY)

    creds = pika.PlainCredentials(AMQP_USER, AMQP_PASS)
    params = pika.ConnectionParameters(
        host=AMQP_HOST,
        port=AMQP_PORT,
        credentials=creds,
        ssl_options=pika.SSLOptions(ctx, server_hostname=AMQP_HOST),
        heartbeat=60,
        blocked_connection_timeout=30
    )
    return pika.BlockingConnection(params)


def push_stream_msg(rk, body_text):
    state["total"] += 1
    state["seq"] += 1
    state["messages"].insert(0, {"rk": rk, "body": body_text})
    del state["messages"][40:]


def update_and_get_deltas(pid, t, g, raw_hist):
    """Calcule la tendance récente (delta_t, delta_g) sur les 6 derniers points."""
    if pid not in l5_hist:
        ht = list(raw_hist.get("t", [t] * 6))[-6:]
        hg = list(raw_hist.get("g", [g] * 6))[-6:]
        if not ht:
            ht = [t]
        if not hg:
            hg = [g]
        l5_hist[pid] = {
            "t": deque(ht, maxlen=8),
            "g": deque(hg, maxlen=8)
        }
    else:
        l5_hist[pid]["t"].append(t)
        l5_hist[pid]["g"].append(g)

    ts = list(l5_hist[pid]["t"])
    gs = list(l5_hist[pid]["g"])
    ref_idx = max(0, len(ts) - 5)
    delta_t = round(float(ts[-1] - ts[ref_idx]), 2)
    delta_g = round(float(gs[-1] - gs[ref_idx]), 1)
    return delta_t, delta_g


def estimate_time_to_critical(t, g, pred_t, pred_g):
    """Estime le délai en minutes avant franchissement d'un seuil critique (Option 1)."""
    if g <= 70 or g >= 225 or t >= 39.0:
        return 0, "Already in critical zone"

    candidates = []
    # Vers hypoglycémie (<= 70)
    if pred_g <= 70 and g > 70 and pred_g < g:
        mins = int(max(1, round(15.0 * (g - 70.0) / (g - pred_g))))
        candidates.append((mins, f"Hypoglycemia (<=70) in ~{mins} min"))
    # Vers hyperglycémie sévère (>= 225)
    if pred_g >= 225 and g < 225 and pred_g > g:
        mins = int(max(1, round(15.0 * (225.0 - g) / (pred_g - g))))
        candidates.append((mins, f"Severe hyperglycemia in ~{mins} min"))
    # Vers forte fièvre (>= 39.0)
    if pred_t >= 39.0 and t < 39.0 and pred_t > t:
        mins = int(max(1, round(15.0 * (39.0 - t) / (pred_t - t))))
        candidates.append((mins, f"High fever (>=39°C) in ~{mins} min"))

    if not candidates:
        return None, "Stable trajectory (+15 min)"
    candidates.sort(key=lambda x: x[0])
    return candidates[0]


def predict_patient_risk_and_forecast(p, raw_hist):
    """Inférence combinée : Option 1 (Régression +15 min) + Classification hybride L3/L5."""
    t = float(p["t"])
    g = float(p["g"])
    fall = 1.0 if p["fall"] else 0.0
    sos = 1.0 if p["sos"] else 0.0
    pump = 1.0 if p["pump"] else 0.0
    high_r = 1.0 if p["pump_high_rate"] else 0.0
    b = float(p["b"])
    l3_level = p["l3_risk_level"]

    # Niveau de seuil cohérent avec les constantes fusionnées (évite la contradiction L3/L4)
    if g <= 70 or t >= 39.0 or fall == 1.0:
        computed_l3_code = 2.0
    elif g > 180 or t >= 38.0 or b < 15:
        computed_l3_code = 1.0
    else:
        computed_l3_code = 0.0
    effective_l3_code = max(L3_RISK_MAP.get(l3_level, 0.0), computed_l3_code)

    delta_t, delta_g = update_and_get_deltas(p["id"], t, g, raw_hist)

    # 1. Option 1 : Prédiction des constantes à +15 minutes (RandomForestRegressor)
    vreg_in = np.array([[t, g, delta_t, delta_g, pump, high_r]])
    pred_vals = VITALS_REG.predict(vreg_in)[0]
    pred_t_15m = round(float(pred_vals[0]), 2)
    pred_g_15m = int(round(float(pred_vals[1])))
    ttc_min, ttc_label = estimate_time_to_critical(t, g, pred_t_15m, pred_g_15m)

    # 2. Classification hybride intégrant les seuils L3 et les tendances (RandomForestClassifier)
    clf_in = np.array([[t, g, fall, sos, pump, high_r, b, effective_l3_code, delta_t, delta_g]])
    probs = RISK_CLF.predict_proba(clf_in)[0]
    pred_idx = int(np.argmax(probs))
    risk_level = RISK_CLASSES[pred_idx]
    confidence = round(float(probs[pred_idx]) * 100, 1)
    urgency = int(min(99, max(0, round(probs[1] * 75 + probs[2] * 99))))

    # Planchers de sécurité clinique et comparaison L3 vs L5
    l3_sync_tag = "Consensus L3+L5"
    if ttc_min == 0:
        risk_level = "CRITICAL"
        urgency = max(urgency, 96)
        l3_sync_tag = (
            "Consensus L3+L5"
            if l3_level == "CRITICAL"
            else f"Critical Zone (L3={l3_level} ➔ L5=CRITICAL)"
        )
    elif l3_level == "CRITICAL" and risk_level != "CRITICAL":
        risk_level = "CRITICAL"
        urgency = max(urgency, 90)
        l3_sync_tag = "Safety Floor (L3 CRITICAL)"
    elif risk_level == "NORMAL" and ttc_min is not None and ttc_min <= 15:
        risk_level = "WATCH"
        urgency = max(urgency, 75)
        l3_sync_tag = f"Forecast Alert (+15m critical in ~{ttc_min}m)"
    elif l3_level == "NORMAL" and risk_level in ("WATCH", "CRITICAL"):
        l3_sync_tag = f"Anticipation IA (L3=NORMAL ➔ L5={risk_level})"
    elif l3_level == "HIGH" and risk_level == "CRITICAL":
        l3_sync_tag = "Escalade IA (L3=HIGH ➔ L5=CRITICAL)"

    # 3. Recommandation d'action + calcul de dose optimale si hyperglycémie
    bed = p["bed"]
    recommended_units = 0
    if (g <= 72 or pred_g_15m <= 70) and pump == 1.0:
        title = (
            "ML Forecast: Imminent hypoglycemia under active pump"
            if g > 72
            else "ML Critical: Hypoglycemia with active pump"
        )
        actions = [
            f"Suspend insulin pump immediately (predicted {pred_g_15m} mg/dL at +15m)",
            f"Dispatch nurse to Bed {bed}"
        ]
        action_type = "suspend_pump"
    elif sos == 1.0:
        title = "ML Critical: Patient SOS emergency"
        actions = ["Dispatch closest nurse and acknowledge SOS"]
        action_type = "ack_sos"
    elif fall == 1.0:
        title = "ML Critical: Fall detected (MPU6050)"
        actions = [f"Send rapid-response team to Bed {bed}"]
        action_type = "ack_fall"
    elif g <= 70:
        title = "ML Critical: Hypoglycemia detected"
        actions = [f"Administer fast carbs immediately (now: {int(g)} mg/dL, +15m: {pred_g_15m} mg/dL)"]
        action_type = "glucose_up"
    elif pred_g_15m <= 70:
        title = "ML Forecast: Imminent hypoglycemia (+15m)"
        actions = [f"Administer fast carbs proactively (forecast: {pred_g_15m} mg/dL)"]
        action_type = "glucose_up"
    elif g > 180 or pred_g_15m >= 195:
        recommended_units = int(min(50, max(10, round(((pred_g_15m - 120.0) / 3.5) / 5.0) * 5)))
        title = f"ML Hyperglycemia: Optimal insulin bolus recommended ({recommended_units}U)"
        actions = [
            f"Administer optimal ML dose: {recommended_units}U (forecast {pred_g_15m} mg/dL at +15m)",
            "Monitor LMP91000 trend after dosing"
        ]
        action_type = "administer_insulin"
    elif t >= 38.0 or pred_t_15m >= 38.5:
        title = "ML Critical: High fever spike" if risk_level == "CRITICAL" else "ML Watch: Fever / upward temp trend"
        actions = [f"Antipyretic protocol (predicted {pred_t_15m:.1f}°C at +15m)"]
        action_type = "cool"
    elif b < 15:
        title = "ML Watch: Wearable battery critical"
        actions = [f"Replace ESP32 battery pack on Bed {bed}"]
        action_type = "battery"
    else:
        title = "ML Early Warning: Multi-factor physiological drift"
        actions = [f"Schedule preventive nurse check at Bed {bed}"]
        action_type = "clinical_review"

    reason = (
        f"[{l3_sync_tag}] RF probs: NORMAL={probs[0]*100:.1f}%, WATCH={probs[1]*100:.1f}%, CRITICAL={probs[2]*100:.1f}% | "
        f"Trends: ΔT={delta_t:+.2f}°C, ΔG={delta_g:+.1f} mg/dL | "
        f"+15m Forecast: {pred_t_15m:.1f}°C, {pred_g_15m} mg/dL ({ttc_label})"
    )

    return {
        "ai_risk_level": risk_level,
        "ai_urgency": urgency,
        "ai_confidence": confidence,
        "l3_sync_tag": l3_sync_tag,
        "delta_t": delta_t,
        "delta_g": delta_g,
        "pred_t_15m": pred_t_15m,
        "pred_g_15m": pred_g_15m,
        "ttc_min": ttc_min,
        "ttc_label": ttc_label,
        "recommended_units": recommended_units,
        "ai_title": title,
        "ai_reason": reason,
        "ai_actions": actions,
        "ai_action_type": action_type
    }


def compute_hospital_operations(patients, current_inv):
    """Option 3 : Prévision de rupture d'insuline (RF Regressor) + Saturation & Réaffectation infirmière."""
    if not patients:
        return state["hospital_ops"]

    active_pumps = sum(1 for p in patients if p["pump"])
    high_rate_pumps = sum(1 for p in patients if p["pump_high_rate"])
    hyper_pts = sum(1 for p in patients if p["g"] > 170 or p["pred_g_15m"] > 180)
    avg_gluc = float(np.mean([p["g"] for p in patients]))

    # Prédiction ML des heures restantes avant passage sous le seuil critique de 20%
    stock_in = np.array([[float(current_inv), active_pumps, high_rate_pumps, hyper_pts, avg_gluc]])
    hours_left = round(float(max(0.0, STOCK_REG.predict(stock_in)[0])), 1)

    if current_inv <= 20 or hours_left <= 2.0:
        stock_status = "CRITICAL"
        stock_advice = f"Urgent pharmacy restock required (<20% in ~{hours_left}h)"
    elif hours_left <= 6.0:
        stock_status = "WATCH"
        stock_advice = f"Schedule preventive restock (stockout in ~{hours_left}h)"
    else:
        stock_status = "STABLE"
        stock_advice = f"Autonomy ~{hours_left}h ({active_pumps} active pumps, {hyper_pts} hyperglycemic)"

    # Calcul de saturation par service (combine présent + prédictions +15 min)
    wards_sat = {}
    for w in WARDS:
        wps = [p for p in patients if p["ward"] == w]
        if not wps:
            wards_sat[w] = 0
            continue
        score = 10  # charge de base
        for p in wps:
            if p["ai_risk_level"] == "CRITICAL":
                score += 36
            elif p["ai_risk_level"] == "WATCH":
                score += 18
            if p["ttc_min"] is not None and p["ttc_min"] <= 15:
                score += 16
            if p["pump"]:
                score += 8
        wards_sat[w] = int(min(100, score))

    max_w = max(wards_sat, key=lambda k: wards_sat[k])
    min_w = min(wards_sat, key=lambda k: wards_sat[k])
    if wards_sat[max_w] >= 55 and (wards_sat[max_w] - wards_sat[min_w]) >= 25:
        staffing_advice = (
            f"Reallocate 1 nurse: Ward {min_w} ({wards_sat[min_w]}% load) "
            f"➔ Ward {max_w} ({wards_sat[max_w]}% predicted load)"
        )
    else:
        staffing_advice = f"Nurse staffing balanced across Wards 4A–4D (peak {wards_sat[max_w]}% in Ward {max_w})"

    pred_crit_15m = sum(
        1 for p in patients if p["pred_g_15m"] <= 70 or p["pred_g_15m"] >= 225 or p["pred_t_15m"] >= 39.0
    )

    return {
        "stockout_hours": hours_left,
        "stock_status": stock_status,
        "stock_advice": stock_advice,
        "wards_saturation": wards_sat,
        "staffing_advice": staffing_advice,
        "predicted_critical_15m": pred_crit_15m,
        "active_pumps": active_pumps,
        "hyper_patients": hyper_pts
    }


def update_patients_for_layer5(l4_patients):
    mapped = []
    for p in l4_patients:
        pump_info = p.get("pump", {})
        is_pumping = (pump_info.get("mode") == "Dosing") or bool(pump_info.get("override"))
        is_high_rate = is_pumping and (str(pump_info.get("rate", "Low")).lower() == "high")

        patient_obj = {
            "id": p["id"],
            "name": p["name"],
            "ward": p.get("ward", "4C"),
            "bed": p["bed"],
            "t": float(p["t"]),
            "g": float(p["g"]),
            "fall": bool(p["fall"]),
            "sos": bool(p["sos"]),
            "pump": is_pumping,
            "pump_high_rate": is_high_rate,
            "pump_display": pump_info.get("display", "Inactive"),
            "b": int(p.get("b", 85)),
            "l3_risk_level": p.get("ml_risk_level", "NORMAL"),
            "l3_flags": p.get("critical_flags", [])
        }
        ai_res = predict_patient_risk_and_forecast(patient_obj, p.get("hist", {}))
        patient_obj.update(ai_res)
        patient_obj["ml_risk_level"] = ai_res["ai_risk_level"]
        mapped.append(patient_obj)

    state["patients"] = mapped
    state["hospital_ops"] = compute_hospital_operations(mapped, state["inv"])


def amqp_listener():
    while True:
        try:
            conn = create_amqp_connection()
            ch = conn.channel()
            ch.queue_declare(queue=AMQP_QUEUE, durable=True)

            def callback(channel, method, properties, body):
                payload = json.loads(body.decode("utf-8"))
                msg_type = payload.get("msg_type", "DECISION_EVENT")

                if msg_type == "DECISION_EVENT":
                    action = payload.get("doctor_action", "")
                    if "ADMINISTER_INSULIN" in action:
                        state["inv"] = max(5, state["inv"] - 4)

                if "patients" in payload and payload["patients"]:
                    update_patients_for_layer5(payload["patients"])

                if msg_type == "DECISION_EVENT":
                    hipaa_hash = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:12]
                    state["hipaa_verified_count"] += 1
                    action = payload.get("doctor_action", "")
                    pid = payload.get("patient_id_num")
                    p_ai = next((x for x in state["patients"] if x["id"] == pid), None)
                    ai_tag = (
                        f" | L3={p_ai['l3_risk_level']} ➔ L5={p_ai['ai_risk_level']} (+15m: {p_ai['pred_g_15m']} mg/dL)"
                        if p_ai else ""
                    )
                    msg_line = (
                        f"[HIPAA:{hipaa_hash}] {payload.get('patient_name')} "
                        f"(Bed {payload.get('bed')}, Ward {payload.get('ward')}) -> "
                        f"{action} by {payload.get('validated_by')}{ai_tag}"
                    )
                    push_stream_msg("ACTION", msg_line)
                    print(f"[Layer 5 AMQPS Decision] {msg_line}")
                else:
                    for p in state["patients"][:4]:
                        rk = f"vitals.{p['ward'].lower()}.bed{p['bed']}"
                        push_stream_msg(
                            rk,
                            f'{{"patient":"{p["name"]}","t":{p["t"]},"g":{int(p["g"])},"pred_15m_g":{p["pred_g_15m"]},"rf":"{p["ai_risk_level"]}"}}'
                        )

                channel.basic_ack(delivery_tag=method.delivery_tag)

            ch.basic_qos(prefetch_count=1)
            ch.basic_consume(queue=AMQP_QUEUE, on_message_callback=callback)
            print(f"[Layer 5 - Business] Connecté à RabbitMQ AMQPS mTLS ({AMQP_HOST}:{AMQP_PORT}, {AMQP_QUEUE})")
            ch.start_consuming()
        except Exception as e:
            print(f"[Layer 5 Attente RabbitMQ AMQPS] {e}")
            time.sleep(2)


@app.route("/")
def serve_dashboard():
    return send_from_directory(app.static_folder, "index.html")


@app.route("/<path:filename>")
def serve_static(filename):
    return send_from_directory(app.static_folder, filename)


@app.route("/api/state", methods=["GET"])
def get_state():
    client_since = int(request.args.get("since", 0))
    diff = state["seq"] - client_since
    new_messages = state["messages"][:diff] if diff > 0 else []
    return jsonify({
        "seq": state["seq"],
        "total": state["total"],
        "hipaa_verified_count": state["hipaa_verified_count"],
        "inv": state["inv"],
        "ai_meta": AI_META,
        "hospital_ops": state["hospital_ops"],
        "messages": new_messages,
        "patients": state["patients"]
    })


@app.route("/api/action", methods=["GET", "POST"])
def execute_layer5_action():
    """Répercute les validations IA (y compris dose d'insuline optimale) sur la Layer 4 via HTTPS."""
    act_type = request.args.get("type", "")
    pid = int(request.args.get("id", 1))
    units = int(request.args.get("units", 20))

    if act_type == "restock":
        state["inv"] = 95
        state["hospital_ops"] = compute_hospital_operations(state["patients"], state["inv"])
        push_stream_msg("ACTION", "Pharmacy restock approved -> Insulin stock at 95% (ML autonomy updated)")
        return jsonify({"ok": True})

    if act_type in ("battery", "clinical_review"):
        push_stream_msg("ACTION", f"AI Triage acknowledged ({act_type}) for patient #{pid}")
        return jsonify({"ok": True})

    mapping = {
        "ack_sos": "ACK_SOS",
        "ack_fall": "CLEAR_FALL",
        "cool": "CLEAR_FEVER",
        "suspend_pump": "SUSPEND_PUMP",
        "glucose_up": "SUSPEND_PUMP",
        "administer_insulin": "ADMINISTER_DOSE"
    }
    l4_action = mapping.get(act_type)
    if l4_action:
        payload = {
            "patient_id_num": pid,
            "source_app": "Layer 5 Predictive Operations Center",
            "action": l4_action,
            "doctor": "Layer 5 ML Engine"
        }
        if l4_action == "ADMINISTER_DOSE":
            payload["units"] = units
        try:
            r = requests.post(
                LAYER4_DECISION_URL,
                json=payload,
                verify=CA_CERT,
                cert=(CLIENT_CERT, CLIENT_KEY),
                timeout=2
            )
            r.raise_for_status()
        except Exception as e:
            print(f"[Layer 5 -> Layer 4 HTTPS Action Error] {e}")

    return jsonify({"ok": True})


if __name__ == "__main__":
    threading.Thread(target=amqp_listener, daemon=True).start()

    server_ssl_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_ssl_ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    server_ssl_ctx.load_cert_chain(certfile=SERVER_CERT, keyfile=SERVER_KEY)

    print("[Layer 5 - Business] Serveur HTTPS démarré sur https://0.0.0.0:8081")
    app.run(host="0.0.0.0", port=8081, ssl_context=server_ssl_ctx)
