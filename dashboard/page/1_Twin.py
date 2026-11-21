"""Digital twin page.

Streamlit shows every file in dashboard/pages/ as an extra page in the
sidebar, so this appears next to the main dashboard automatically.

What it does:
  1. Loads drying data (a real CSV from data/, or a synthetic demo run).
  2. Fits the twin (k and floor) on the first 70% of the data.
  3. Compares the twin's prediction with the remaining 30% (predicted vs actual).
  4. Predicts moisture 1, 3, 6, 12 hours (or any hours you type) ahead.
  5. Lets you try a what-if: what if the temperature were different?
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "twin"))  # so "import model" finds twin/model.py
import model  # noqa: E402

DATA_DIR = ROOT / "data"

st.set_page_config(page_title="Soil Digital Twin", layout="wide")
st.title("Soil Behaviour Digital Twin")

# ---------------------------------------------------------------- data source
st.sidebar.header("Twin settings")
source = st.sidebar.radio("Data source", ["Synthetic demo", "Real CSV from data/"])

if source == "Synthetic demo":
    df = model.make_synthetic(hours=14)
    st.warning(
        "SYNTHETIC DATA: this is a computer-generated drying curve used to test "
        "the twin. It is not a measurement from the soil sensor."
    )
else:
    files = sorted(DATA_DIR.glob("*.csv"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not files:
        st.info("No CSV files in data/ yet. Switch to 'Synthetic demo' or run logger.py.")
        st.stop()
    name = st.sidebar.selectbox("CSV file", [f.name for f in files])
    df = pd.read_csv(DATA_DIR / name)
    df["laptop_time"] = pd.to_datetime(df["laptop_time"], errors="coerce")
    for c in ["moisture_pct", "pump_on"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df.dropna(subset=["laptop_time", "moisture_pct"]).sort_values("laptop_time")
    st.caption(f"Real data from {name}: {len(df)} rows")
    if df["pump_on"].fillna(0).sum() > 0:
        st.info(
            "This file contains pump-on rows. The model fits drying only, so "
            "for the best fit use a run where the pump stayed off."
        )

# ------------------------------------------------------------------ fit + test
train_frac = st.sidebar.slider("Fraction of data used to fit", 0.3, 0.9, 0.7, 0.05)
cut = int(len(df) * train_frac)
train, test = df.iloc[:cut], df.iloc[cut:]

try:
    k, floor = model.fit_drying(train)
except ValueError as e:
    st.error(f"Cannot fit the twin yet: {e}")
    st.stop()

st.subheader("1. Fitted twin parameters")
c1, c2, c3 = st.columns(3)
c1.metric("Drying rate k (per hour)", f"{k:.3f}")
c2.metric("Moisture floor (%)", f"{floor:.1f}")
c3.metric("Half-life of excess moisture", f"{np.log(2) / k:.1f} h",
          help="Time for (moisture - floor) to halve.")

# ------------------------------------------------- predicted vs actual (test part)
st.subheader("2. Predicted vs actual (on data the twin did not see)")
t_test = (test["laptop_time"] - test["laptop_time"].iloc[0]).dt.total_seconds() / 3600
m_start = test["moisture_pct"].iloc[0]
pred = floor + (m_start - floor) * np.exp(-k * t_test.to_numpy())

compare = pd.DataFrame(
    {"Actual": test["moisture_pct"].to_numpy(), "Twin prediction": pred},
    index=test["laptop_time"],
)
st.line_chart(compare)
e1, e2 = st.columns(2)
e1.metric("RMSE", f"{model.rmse(test['moisture_pct'], pred):.2f} % points")
e2.metric("Average error", f"{model.mape(test['moisture_pct'], pred):.1f} %")

# ------------------------------------------------------------- future prediction
st.subheader("3. Predict the future")
m_now = float(df["moisture_pct"].iloc[-1])
st.write(f"Current moisture (latest reading): **{m_now:.1f} %**")

cols = st.columns(4)
for col, h in zip(cols, [1, 3, 6, 12]):
    p = model.predict_at(m_now, h, k, floor)
    col.metric(f"In {h} h", f"{p:.1f} %", f"{p - m_now:+.1f}", delta_color="off")

custom_h = st.number_input("Or choose your own hours ahead", 1.0, 72.0, 24.0, 1.0)
st.write(f"Predicted moisture in {custom_h:.0f} h: "
         f"**{model.predict_at(m_now, custom_h, k, floor):.1f} %**")

# --------------------------------------------------------------------- what-if
st.subheader("4. What-if: change the temperature")
dT = st.slider("Temperature change (°C)", -10, 15, 5)
k_new = model.k_with_temperature(k, dT)
horizon = st.slider("Look ahead (hours)", 1, 48, 12)
t1, base = model.predict_curve(m_now, horizon, k, floor, steps_per_hour=4)
_, whatif = model.predict_curve(m_now, horizon, k_new, floor, steps_per_hour=4)
st.line_chart(pd.DataFrame(
    {"Normal conditions": base, f"Temperature {dT:+d} °C": whatif}, index=t1
))
st.caption(
    "ASSUMPTION: drying rate k changes by 3% per °C. This number is an estimate, "
    "not measured yet. It should be fitted from real data in the next phase."
)
