"""Soil moisture digital twin (simple version).

THE IDEA
    Wet soil dries fast, almost-dry soil dries slowly. So the drying speed
    depends on how far moisture is above a "floor" (the driest the soil gets):

        dm/dt = -k * (m - floor)

    Solving this gives the formula we use (exponential decay):

        m(t + dt) = floor + (m - floor) * exp(-k * dt)

    k      = how fast it dries (per hour). Bigger k = faster drying.
    floor  = moisture level the soil settles at (%).
    dt     = time step in hours.

    "Fitting" means finding the k and floor that make the model's curve
    match the real (or synthetic) data as closely as possible.
"""
import numpy as np
import pandas as pd
from scipy.optimize import least_squares


# ---------------------------------------------------------------- the model
def predict_curve(m0, hours, k, floor, steps_per_hour=1):
    """Predict moisture from now up to `hours` ahead.
    Returns (time_in_hours array, moisture array)."""
    t = np.linspace(0, hours, int(hours * steps_per_hour) + 1)
    m = floor + (m0 - floor) * np.exp(-k * t)
    return t, m


def predict_at(m0, hours, k, floor):
    """Predicted moisture exactly `hours` ahead (a single number)."""
    return float(floor + (m0 - floor) * np.exp(-k * hours))


# ------------------------------------------------------------------ fitting
def _hours_since_start(times):
    return (times - times.iloc[0]).dt.total_seconds().to_numpy() / 3600.0


def fit_drying(df):
    """Fit k and floor using only rows where the pump is OFF.
    df needs columns: laptop_time (datetime), moisture_pct, pump_on.
    Returns (k, floor)."""
    d = df[df["pump_on"] == 0].dropna(subset=["moisture_pct"])
    t = _hours_since_start(d["laptop_time"])
    m = d["moisture_pct"].to_numpy()
    if len(d) < 10 or t[-1] <= 0:
        raise ValueError("Need at least 10 pump-off rows spread over some time.")

    def residuals(params):
        k, floor = params
        # difference between model and data, at every point
        return (floor + (m[0] - floor) * np.exp(-k * t)) - m

    # start guesses, then bounds keep the answer physically sensible
    result = least_squares(
        residuals,
        x0=[0.05, max(0.0, m.min() - 5)],
        bounds=([1e-4, 0.0], [5.0, m.min() + 1e-6]),
    )
    k, floor = result.x
    return float(k), float(floor)


# ------------------------------------------------------------ error measures
def rmse(actual, predicted):
    """Root-mean-square error, in moisture % points."""
    actual, predicted = np.asarray(actual), np.asarray(predicted)
    return float(np.sqrt(np.mean((actual - predicted) ** 2)))


def mape(actual, predicted):
    """Average percentage error."""
    actual, predicted = np.asarray(actual), np.asarray(predicted)
    return float(np.mean(np.abs((actual - predicted) / actual)) * 100)


# --------------------------------------------------------- what-if scenarios
def k_with_temperature(k, temp_change_c, per_degree=0.03):
    """WHAT-IF: hotter air dries soil faster.
    ASSUMPTION (not measured): k grows 3% per degree C. Replace
    `per_degree` with a value fitted from real data when available."""
    return k * (1 + per_degree * temp_change_c)


# --------------------------------------------------- synthetic test data
def make_synthetic(hours=48, step_minutes=10, k=0.06, floor=22.0, m0=62.0,
                   noise=0.4, seed=1):
    """Make a fake drying run with the SAME columns as the real CSV.
    We know the true k and floor, so we can check the fit recovers them.
    Label this as SYNTHETIC wherever you show it."""
    rng = np.random.default_rng(seed)
    n = int(hours * 60 / step_minutes)
    t_h = np.arange(n) * step_minutes / 60
    m = floor + (m0 - floor) * np.exp(-k * t_h) + rng.normal(0, noise, n)
    start = pd.Timestamp("2026-11-20 08:00:00")
    return pd.DataFrame({
        "laptop_time": start + pd.to_timedelta(t_h, unit="h"),
        "esp_ms": (t_h * 3600 * 1000).astype(int),
        "raw": (3000 - m * 15).astype(int),
        "moisture_pct": m.round(1),
        "temp_c": (27 + rng.normal(0, 0.3, n)).round(1),
        "humidity_pct": (55 + rng.normal(0, 1, n)).round(1),
        "pump_on": 0,
        "pump_total_s": 0.0,
    })


if __name__ == "__main__":
    # Quick self-test:  python twin/model.py
    df = make_synthetic()
    cut = int(len(df) * 0.7)                      # 70% train, 30% test
    k, floor = fit_drying(df.iloc[:cut])
    print(f"Fitted k={k:.3f} (true 0.060), floor={floor:.1f} (true 22.0)")
    test = df.iloc[cut:]
    t_test = _hours_since_start(test["laptop_time"])
    pred = floor + (test["moisture_pct"].iloc[0] - floor) * np.exp(-k * t_test)
    print(f"Test RMSE = {rmse(test['moisture_pct'], pred):.2f} % points")
