"""Smart irrigation dashboard.

Run from the repo root:
    streamlit run dashboard/app.py
Reads the newest CSV in data/ and shows the live state plus a 24-hour chart.
"""
import time
from pathlib import Path

import pandas as pd
import streamlit as st

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

st.set_page_config(page_title="Smart Irrigation Twin", layout="wide")
st.title("Smart Irrigation Dashboard")

# ---------- sidebar ----------
st.sidebar.header("Settings")
ml_per_s = st.sidebar.number_input(
    "Pump flow (ml per second)",
    min_value=0.0, value=10.0, step=0.5,
    help="ETE-2 measures this: run 'pump 10', measure the water, divide by 10.",
)
hours = st.sidebar.slider("Chart window (hours)", 1, 48, 24)
auto = st.sidebar.checkbox("Auto-refresh", value=True)
interval = st.sidebar.number_input("Refresh every (s)", 2, 120, 5)

# ---------- find newest CSV ----------
files = sorted(DATA_DIR.glob("*.csv"), key=lambda p: p.stat().st_mtime, reverse=True)
if not files:
    st.warning(f"No CSV files found in {DATA_DIR}. Run logger.py first.")
    st.stop()

names = [f.name for f in files]
choice = st.sidebar.selectbox("Data file (newest first)", names, index=0)
path = DATA_DIR / choice

# ---------- load ----------
try:
    df = pd.read_csv(path)
except Exception as e:
    st.error(f"Could not read {path.name}: {e}")
    st.stop()

if df.empty:
    st.info("The file has a header but no rows yet.")
    st.stop()

df["laptop_time"] = pd.to_datetime(df["laptop_time"], errors="coerce")
for col in ["raw", "moisture_pct", "temp_c", "humidity_pct", "pump_on", "pump_total_s"]:
    df[col] = pd.to_numeric(df[col], errors="coerce")
df = df.dropna(subset=["laptop_time"]).sort_values("laptop_time")

if df.empty:
    st.info("No valid rows to show yet.")
    st.stop()

# ---------- total water used ----------
# pump_total_s resets to 0 if the ESP32 restarts, so add up only the increases.
tot = df["pump_total_s"].ffill().fillna(0)
step = tot.diff().fillna(tot.iloc[0])
step = step.where(step >= 0, tot)  # after a reset, the new value is fresh pump time
pump_seconds = float(step.sum())
water_ml = pump_seconds * ml_per_s

# ---------- current values ----------
last = df.iloc[-1]
c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Soil moisture", f"{last['moisture_pct']:.1f} %")
c2.metric("Temperature", f"{last['temp_c']:.1f} °C")
c3.metric("Humidity", f"{last['humidity_pct']:.1f} %")
c4.metric("Pump", "ON" if last["pump_on"] == 1 else "OFF")
c5.metric("Water used", f"{water_ml:.0f} ml", f"{pump_seconds:.0f} s of pumping", delta_color="off")

st.caption(f"File: {path.name}  |  {len(df)} rows  |  last reading {last['laptop_time']}")

# ---------- charts (window ends at the latest reading, so fake data works too) ----------
cutoff = df["laptop_time"].max() - pd.Timedelta(hours=hours)
win = df[df["laptop_time"] >= cutoff].set_index("laptop_time")

st.subheader(f"Soil moisture, last {hours} h")
st.line_chart(win[["moisture_pct"]])

left, right = st.columns(2)
with left:
    st.subheader("Temperature (°C)")
    st.line_chart(win[["temp_c"]])
with right:
    st.subheader("Humidity (%)")
    st.line_chart(win[["humidity_pct"]])

st.subheader("Pump state (1 = on)")
st.area_chart(win[["pump_on"]])

with st.expander("Latest 20 rows"):
    st.dataframe(df.tail(20), use_container_width=True)

# ---------- auto refresh ----------
if auto:
    time.sleep(interval)
    st.rerun()
