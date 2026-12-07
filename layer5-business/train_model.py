import numpy as np
from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
from sklearn.model_selection import train_test_split
from sklearn.metrics import accuracy_score, r2_score, mean_absolute_error
import joblib

CLF_FEATURES = [
    "temp_c", "glucose_mg_dl", "fall", "sos",
    "pump_active", "pump_high_rate", "battery_pct",
    "l3_risk_code", "delta_t", "delta_g"
]
VITALS_REG_FEATURES = [
    "temp_c", "glucose_mg_dl", "delta_t", "delta_g",
    "pump_active", "pump_high_rate"
]
STOCK_REG_FEATURES = [
    "current_inv_pct", "active_pumps", "high_rate_pumps",
    "hyper_patients", "avg_hospital_glucose"
]

def compute_l3_rule_code(t, g, fall, b):
    """Reproduit exactement les seuils déterministes du Layer 3 (app.py)."""
    if g <= 70 or t >= 39.0 or fall == 1.0:
        return 2.0  # CRITICAL
    if g > 180 or t >= 38.0 or b < 15:
        return 1.0  # HIGH
    return 0.0      # NORMAL

def generate_patient_datasets(n_samples=5000, seed=42):
    """Génère les jeux d'entraînement pour le classificateur hybride ET le régresseur +15 min."""
    rng = np.random.default_rng(seed)
    X_clf, y_clf = [], []
    X_vreg, y_vreg = [], []

    # 1. Patients stables (35%)
    n_norm = int(n_samples * 0.35)
    for _ in range(n_norm):
        t = float(np.clip(rng.normal(36.9, 0.25), 36.0, 37.5))
        g = float(np.clip(rng.normal(108, 14), 78, 145))
        dt = float(rng.normal(0.0, 0.06))
        dg = float(rng.normal(0.0, 2.5))
        pump = float(rng.binomial(1, 0.15))
        high_r = 0.0
        b = float(rng.uniform(22, 100))
        l3 = compute_l3_rule_code(t, g, 0.0, b)

        pred_t = float(np.clip(t + dt * 2.2 + rng.normal(0, 0.05), 35.5, 41.5))
        pred_g = float(np.clip(g + dg * 2.0 - (10.0 if pump else 0.0) + rng.normal(0, 2.0), 35, 300))

        X_clf.append([t, g, 0.0, 0.0, pump, high_r, b, l3, dt, dg])
        y_clf.append(0)
        X_vreg.append([t, g, dt, dg, pump, high_r])
        y_vreg.append([pred_t, pred_g])

    # 2. Patients WATCH — inclut des cas où Layer 3 dit NORMAL (anticipation +15 min & dérives) (30%)
    n_watch = int(n_samples * 0.30)
    for _ in range(n_watch):
        scenario = rng.choice(["fever", "hyper", "battery", "combo_drift", "early_hypo_trend", "early_fever_trend"])
        t = float(np.clip(rng.normal(36.9, 0.25), 36.0, 37.6))
        g = float(np.clip(rng.normal(112, 15), 78, 150))
        dt = float(rng.normal(0.0, 0.06))
        dg = float(rng.normal(0.0, 2.5))
        pump = float(rng.binomial(1, 0.25))
        high_r = float(rng.binomial(1, 0.3)) if pump else 0.0
        b = float(rng.uniform(25, 100))

        if scenario == "fever":
            t = float(rng.uniform(38.0, 38.8))
            dt = float(rng.uniform(0.05, 0.35))
        elif scenario == "hyper":
            g = float(rng.uniform(181, 220))
            dg = float(rng.uniform(2.0, 12.0))
        elif scenario == "battery":
            b = float(rng.uniform(3, 14.5))
        elif scenario == "combo_drift":
            # L3 = NORMAL, mais dérive combinée
            t = float(rng.uniform(37.6, 37.95))
            g = float(rng.uniform(155, 179))
            dt = float(rng.uniform(0.10, 0.30))
            dg = float(rng.uniform(4.0, 12.0))
        elif scenario == "early_hypo_trend":
            # L3 = NORMAL (g > 70), mais chute rapide avec pompe active -> alerte préventive!
            g = float(rng.uniform(76, 108))
            dg = float(rng.uniform(-16.0, -7.0))
            pump = 1.0
            high_r = float(rng.binomial(1, 0.5))
        elif scenario == "early_fever_trend":
            # L3 = NORMAL (<38°C), mais montée rapide de température
            t = float(rng.uniform(37.5, 37.95))
            dt = float(rng.uniform(0.25, 0.65))

        l3 = compute_l3_rule_code(t, g, 0.0, b)
        pump_drop = 26.0 if (pump and high_r) else (14.0 if pump else 0.0)
        pred_t = float(np.clip(t + dt * 2.5 + rng.normal(0, 0.06), 35.5, 41.5))
        pred_g = float(np.clip(g + dg * 2.2 - pump_drop + rng.normal(0, 2.5), 35, 300))

        X_clf.append([t, g, 0.0, 0.0, pump, high_r, b, l3, dt, dg])
        y_clf.append(1)
        X_vreg.append([t, g, dt, dg, pump, high_r])
        y_vreg.append([pred_t, pred_g])

    # 3. Patients CRITICAL — urgences franches + imminence critique <15 min (35%)
    n_crit = n_samples - n_norm - n_watch
    for _ in range(n_crit):
        scenario = rng.choice([
            "hypo_pump", "hypo_sev", "sos", "fall",
            "high_fever", "hyper_sev", "imminent_hypo_crash"
        ])
        t = float(np.clip(rng.normal(37.0, 0.3), 36.2, 37.8))
        g = float(np.clip(rng.normal(112, 16), 75, 160))
        dt = float(rng.normal(0.0, 0.08))
        dg = float(rng.normal(0.0, 3.0))
        fall, sos = 0.0, 0.0
        pump = float(rng.binomial(1, 0.3))
        high_r = float(rng.binomial(1, 0.4)) if pump else 0.0
        b = float(rng.uniform(20, 100))

        if scenario == "hypo_pump":
            g = float(rng.uniform(42, 72))
            dg = float(rng.uniform(-22.0, -5.0))
            pump = 1.0
            high_r = float(rng.binomial(1, 0.6))
        elif scenario == "hypo_sev":
            g = float(rng.uniform(40, 69))
            dg = float(rng.uniform(-15.0, -2.0))
        elif scenario == "sos":
            sos = 1.0
        elif scenario == "fall":
            fall = 1.0
        elif scenario == "high_fever":
            t = float(rng.uniform(39.0, 40.8))
            dt = float(rng.uniform(0.1, 0.8))
        elif scenario == "hyper_sev":
            g = float(rng.uniform(225, 290))
            dg = float(rng.uniform(5.0, 20.0))
        elif scenario == "imminent_hypo_crash":
            # L3 = NORMAL (g = 72..92), mais pompe High + chute brutale (-16 à -30) -> CRITICAL préventif!
            g = float(rng.uniform(72, 92))
            dg = float(rng.uniform(-30.0, -15.0))
            pump = 1.0
            high_r = 1.0

        l3 = compute_l3_rule_code(t, g, fall, b)
        pump_drop = 26.0 if (pump and high_r) else (14.0 if pump else 0.0)
        pred_t = float(np.clip(t + dt * 2.5 + rng.normal(0, 0.07), 35.5, 41.5))
        pred_g = float(np.clip(g + dg * 2.2 - pump_drop + rng.normal(0, 2.5), 35, 300))

        X_clf.append([t, g, fall, sos, pump, high_r, b, l3, dt, dg])
        y_clf.append(2)
        X_vreg.append([t, g, dt, dg, pump, high_r])
        y_vreg.append([pred_t, pred_g])

    return (
        np.array(X_clf, dtype=float),
        np.array(y_clf, dtype=int),
        np.array(X_vreg, dtype=float),
        np.array(y_vreg, dtype=float)
    )

def generate_hospital_stock_dataset(n_samples=3000, seed=42):
    """Option 3 : Jeu d'entraînement pour prédire les heures restantes avant rupture d'insuline (<20%)."""
    rng = np.random.default_rng(seed)
    X, y = [], []
    for _ in range(n_samples):
        inv = float(rng.uniform(5, 100))
        active_pumps = int(rng.integers(0, 9))
        high_rate = int(rng.integers(0, active_pumps + 1)) if active_pumps > 0 else 0
        hyper_pts = int(rng.integers(0, 8))
        avg_g = float(np.clip(rng.normal(115 + hyper_pts * 9, 14), 80, 230))

        # Consommation horaire estimée en % du stock hospitalier
        hourly_burn_pct = (
            1.2
            + active_pumps * 2.6
            + high_rate * 2.1
            + hyper_pts * 1.3
            + max(0.0, avg_g - 130.0) * 0.05
        )
        if inv <= 20.0:
            hours_left = 0.0
        else:
            hours_left = float(np.clip((inv - 20.0) / hourly_burn_pct + rng.normal(0, 0.25), 0.1, 48.0))

        X.append([inv, active_pumps, high_rate, hyper_pts, avg_g])
        y.append(hours_left)

    return np.array(X, dtype=float), np.array(y, dtype=float)

def main():
    # --- Modèles 1 & 2 : Triage hybride (Classification) + Prédiction +15 min (Régression) ---
    X_clf, y_clf, X_vreg, y_vreg = generate_patient_datasets(n_samples=5000, seed=42)

    Xc_tr, Xc_te, yc_tr, yc_te = train_test_split(X_clf, y_clf, test_size=0.2, random_state=42, stratify=y_clf)
    risk_clf = RandomForestClassifier(n_estimators=100, max_depth=12, min_samples_leaf=2, random_state=42)
    risk_clf.fit(Xc_tr, yc_tr)
    clf_acc = round(float(accuracy_score(yc_te, risk_clf.predict(Xc_te))) * 100, 1)

    Xv_tr, Xv_te, yv_tr, yv_te = train_test_split(X_vreg, y_vreg, test_size=0.2, random_state=42)
    vitals_reg = RandomForestRegressor(n_estimators=80, max_depth=12, min_samples_leaf=2, random_state=42)
    vitals_reg.fit(Xv_tr, yv_tr)
    yv_pred = vitals_reg.predict(Xv_te)
    vitals_r2 = round(float(r2_score(yv_te, yv_pred)), 3)
    mae_temp = round(float(mean_absolute_error(yv_te[:, 0], yv_pred[:, 0])), 2)
    mae_gluc = round(float(mean_absolute_error(yv_te[:, 1], yv_pred[:, 1])), 1)

    # --- Modèle 3 (Option 3) : Prévision de rupture de stock d'insuline ---
    Xs, ys = generate_hospital_stock_dataset(n_samples=3000, seed=42)
    Xs_tr, Xs_te, ys_tr, ys_te = train_test_split(Xs, ys, test_size=0.2, random_state=42)
    stock_reg = RandomForestRegressor(n_estimators=80, max_depth=10, random_state=42)
    stock_reg.fit(Xs_tr, ys_tr)
    stock_r2 = round(float(r2_score(ys_te, stock_reg.predict(Xs_te))), 3)

    bundle = {
        "risk_clf": risk_clf,
        "vitals_reg": vitals_reg,
        "stock_reg": stock_reg,
        "meta": {
            "algorithm": "Hybrid RF Classifier + Multi-Output Regressor + Ops Stock Regressor",
            "n_estimators": 100,
            "test_accuracy_pct": clf_acc,
            "vitals_r2": vitals_r2,
            "vitals_mae_temp_c": mae_temp,
            "vitals_mae_gluc_mg": mae_gluc,
            "stock_r2": stock_r2,
            "clf_features": CLF_FEATURES,
            "vitals_features": VITALS_REG_FEATURES,
            "stock_features": STOCK_REG_FEATURES
        }
    }

    joblib.dump(bundle, "clinical_risk_model.joblib")
    print(f"[Layer 5 AI Build] 1. Risk Classifier Accuracy : {clf_acc}%")
    print(f"[Layer 5 AI Build] 2. +15m Vitals Regressor R² : {vitals_r2} (MAE Temp: ±{mae_temp}°C, MAE Gluc: ±{mae_gluc} mg/dL)")
    print(f"[Layer 5 AI Build] 3. Insulin Stock Regressor R²: {stock_r2}")

if __name__ == "__main__":
    main()
