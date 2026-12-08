"""Helpers for reading the CSV written by logger.py (data from the ESP32 rig)."""
import glob
import os

import pandas as pd

# Columns written by logger.py. Only the first two are essential.
REQUIRED = ["laptop_time", "moisture_pct"]
NUMERIC = ["esp_ms", "raw", "moisture_pct", "temp_c", "humidity_pct", "pump_on", "pump_total_s"]


def newest_log(folder):
    """Path of the most recently modified log_*.csv in a folder, or None."""
    paths = glob.glob(os.path.join(folder, "log_*.csv"))
    return max(paths, key=os.path.getmtime) if paths else None


def is_fake(name):
    """logger.py --fake writes files with 'fake' in the name."""
    return "fake" in os.path.basename(str(name)).lower()


def load_rig_csv(source):
    """Read a logger.py CSV (path or uploaded file) into a clean DataFrame.

    Adds `hours` (time since the first row). Missing optional columns are filled in.
    Raises ValueError with a readable message if the file cannot be used.
    """
    try:
        df = pd.read_csv(source)
    except Exception as exc:  # unreadable, empty, or being written at this moment
        raise ValueError(f"Could not read the CSV yet ({exc}).") from exc

    missing = [c for c in REQUIRED if c not in df.columns]
    if missing:
        raise ValueError(
            "This does not look like a logger.py file. Missing columns: " + ", ".join(missing)
        )

    df["laptop_time"] = pd.to_datetime(df["laptop_time"], errors="coerce")
    for col in NUMERIC:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    for col, default in [("temp_c", float("nan")), ("humidity_pct", float("nan")),
                         ("pump_on", 0), ("pump_total_s", 0.0)]:
        if col not in df.columns:
            df[col] = default
    df["pump_on"] = df["pump_on"].fillna(0)
    df["pump_total_s"] = df["pump_total_s"].ffill().fillna(0.0)

    df = df.dropna(subset=["laptop_time", "moisture_pct"]).sort_values("laptop_time")
    df = df.reset_index(drop=True)
    if df.empty:
        raise ValueError("The file has no usable rows yet. Is logger.py running?")

    df["hours"] = (df["laptop_time"] - df["laptop_time"].iloc[0]).dt.total_seconds() / 3600.0
    return df


def pump_bursts(df):
    """Row numbers where a pump burst starts.

    A row counts as 'pump active' if pump_on is 1 or the cumulative pump time went up
    since the previous row (a 5 s burst can start and end between two 10 s prints).
    Consecutive active rows are counted as one burst.
    """
    increased = df["pump_total_s"].diff().fillna(0) > 0
    active = increased | (df["pump_on"] == 1)
    starts = active & ~active.shift(1, fill_value=False)
    return df.index[starts].tolist()
