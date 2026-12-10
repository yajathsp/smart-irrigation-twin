"""Twin control page: what the twin decided, and what it would do right now.

The decisions come from data/decisions_*.csv, written by `logger.py --twin` (advice only)
or `logger.py --twin-control` (the twin sends the pump commands). This page only reads files.
"""
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "twin"))
from controller import Params, TwinController  # noqa: E402
from rig_data import load_rig_csv, newest_log  # noqa: E402

DATA_DIR = ROOT / "data"
st.set_page_config(page_title="Twin Control", layout="wide")
st.title("Twin Control: the twin decides when to water")

st.sidebar.header("What-would-it-do settings")
low = st.sidebar.number_input("Lower threshold (%)", 0.0, 100.0, 35.0, 1.0)
high = st.sidebar.number_input("Upper threshold (%)", 0.0, 100.0, 55.0, 1.0)
horizon = st.sidebar.slider("Forecast horizon (hours)", 0.25, 6.0, 1.0, 0.25)
auto = st.sidebar.checkbox("Auto-refresh", value=True)
interval = st.sidebar.select_slider("Refresh every (s)", [5, 10, 30], value=10)


@st.fragment(run_every=interval if auto else None)
def body():
    log = newest_log(str(DATA_DIR))
    if log is None:
        st.info("No log_*.csv in data/ yet. Run logger.py first.")
        return
    try:
        df = load_rig_csv(log)
    except ValueError as err:
        st.warning(str(err))
        return
    if "fake" in Path(log).name.lower():
        st.warning("This log contains FAKE test data. Do not present it as real results.")

    st.subheader("What the twin would do right now")
    ctl = TwinController(Params(low=low, high=high, horizon_h=horizon))
    d = ctl.step(df, datetime.now())
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Moisture", f"{d['moisture']:.1f} %")
    c2.metric(f"Forecast in {horizon:g} h", "n/a" if pd.isna(d["predicted"]) else f"{d['predicted']:.1f} %")
    c3.metric("Drying rate k", "n/a" if pd.isna(d["k"]) else f"{d['k']:.3f} /h")
    c4.metric("Decision", f"PUMP {d['seconds']} s" if d["action"] == "pump" else "HOLD")
    st.write(f"Reason: {d['reason']}")
    st.caption("This is a preview from a fresh controller. The logger's own decisions are listed below.")

    files = sorted(DATA_DIR.glob("decisions_*.csv"), key=lambda p: p.stat().st_mtime, reverse=True)
    st.subheader("Decisions made by the logger")
    if not files:
        st.info("No decisions file yet. Start the logger with --twin (advice) or --twin-control (acts).")
        return
    dec = pd.read_csv(files[0])
    dec["time"] = pd.to_datetime(dec["time"], errors="coerce")
    st.caption(f"{files[0].name} | {len(dec)} decisions | "
               f"{int((dec['sent'] == 1).sum())} pump commands actually sent")
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=df["laptop_time"], y=df["moisture_pct"], name="Measured moisture", mode="lines"))
    fc = dec.dropna(subset=["predicted"])
    if len(fc):
        fig.add_trace(go.Scatter(x=fc["time"], y=fc["predicted"], name="Twin forecast (at that time)",
                                 mode="lines", line=dict(dash="dot")))
    pumps = dec[dec["action"] == "pump"]
    if len(pumps):
        fig.add_trace(go.Scatter(x=pumps["time"], y=pumps["moisture"], mode="markers", name="Twin ordered pump",
                                 marker=dict(size=11, color="deepskyblue", symbol="triangle-down")))
    fig.add_hline(y=low, line_dash="dash"); fig.add_hline(y=high, line_dash="dash")
    fig.update_layout(height=420, yaxis=dict(range=[0, 100]), margin=dict(l=20, r=20, t=20, b=20))
    st.plotly_chart(fig, use_container_width=True)
    st.dataframe(dec.tail(30).iloc[::-1], use_container_width=True, hide_index=True)


body()
