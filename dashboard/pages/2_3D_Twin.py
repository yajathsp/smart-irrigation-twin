"""3D digital twin page.

Shows the soil as a 3D volume driven by the real logged data in data/.
  - "Measured": the picture for the latest reading (or any earlier one, using the slider).
  - "Twin prediction": the picture for N hours ahead, using the k and floor fitted by twin/model.py.

The colour field is a conceptual estimate anchored to the ONE moisture sensor (pink marker).
It is not measured at several depths. This page only reads CSV files and never controls the pump.
"""
import sys
from datetime import datetime
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "twin"))  # so "import model" finds twin/model.py
import model  # noqa: E402
from rig_data import is_fake, load_rig_csv, newest_log, pump_bursts  # noqa: E402
from soil_3d import make_soil_figure  # noqa: E402

DATA_DIR = ROOT / "data"

st.set_page_config(page_title="3D Digital Twin", layout="wide")
st.title("3D Soil Digital Twin")

# ---------- sidebar (must be outside the auto-refreshing fragment) ----------
st.sidebar.header("3D twin settings")
view = st.sidebar.radio("Show", ["Measured", "Twin prediction"])
hours_ahead = st.sidebar.slider("Predict hours ahead", 1, 48, 6) if view == "Twin prediction" else 0
sensor_depth = st.sidebar.slider("Sensor depth in tray (0 = surface, 1 = bottom)", 0.1, 1.0, 0.5, 0.05)
auto = st.sidebar.checkbox("Auto-refresh", value=True)
interval = st.sidebar.select_slider("Refresh every (s)", [2, 5, 10, 30], value=5)


@st.fragment(run_every=interval if auto else None)
def body():
    files = sorted(DATA_DIR.glob("*.csv"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not files:
        st.info(f"No CSV files in {DATA_DIR} yet. Run logger.py first.")
        return
    path = files[0]
    try:
        df = load_rig_csv(path)
    except ValueError as err:
        st.warning(str(err))
        return

    if is_fake(path.name):
        st.warning(f"{path.name} contains FAKE test data. Do not present it as real results.")
    st.caption(f"Newest file: {path.name} | {len(df)} rows | last reading {df['laptop_time'].iloc[-1]}")

    n = len(df)
    idx = n - 1
    if view == "Measured" and n > 1:
        if not st.checkbox("Show the latest reading", value=True, key="follow"):
            idx = st.slider("Reading number", 0, n - 1, n - 1, key="idx")
    row = df.iloc[idx]

    age = (datetime.now() - df["laptop_time"].iloc[-1]).total_seconds()
    if idx == n - 1 and age > 60:
        st.info(f"The newest reading is {age / 60:.0f} min old. Is logger.py still running?")

    moisture = float(row["moisture_pct"])
    bursts = pump_bursts(df)
    recent = [(float(df.loc[b, "hours"]), 0.0) for b in bursts
              if 0 <= (row["laptop_time"] - df.loc[b, "laptop_time"]).total_seconds() <= 3600]

    c1, c2, c3 = st.columns(3)
    c1.metric("Measured moisture", f"{moisture:.1f} %")
    pump_now = bool(row["pump_on"] == 1) and view == "Measured"

    if view == "Twin prediction":
        try:
            k, floor = model.fit_drying(df)
        except ValueError as err:
            st.warning(f"Cannot fit the twin yet: {err}")
            return
        shown = model.predict_at(moisture, hours_ahead, k, floor)
        c2.metric(f"Predicted in {hours_ahead} h", f"{shown:.1f} %", f"{shown - moisture:+.1f}", delta_color="off")
        c3.metric("Drying rate k", f"{k:.3f} /h")
        recent = []
        st.caption("Prediction assumes no watering. It uses the same drying model as the Soil Digital Twin page.")
    else:
        shown = moisture
        c2.metric("Pump", "ON" if pump_now else "OFF")
        c3.metric("Pump bursts so far", str(len([b for b in bursts if b <= idx])))

    fig = make_soil_figure(
        average_moisture=shown,
        initial_moisture=float(df["moisture_pct"].iloc[0]),
        irrigation_events=recent,
        duration_hours=float(df["hours"].iloc[-1]),
        pump_active=pump_now,
        sensor_pos=(0.75, 0.25, -sensor_depth),
    )
    st.plotly_chart(fig, use_container_width=True)
    st.caption(
        "Conceptual spatial estimate anchored to the single soil sensor (pink marker). "
        "Moisture is not measured at multiple depths or positions. Drag to rotate, scroll to zoom."
    )


body()
