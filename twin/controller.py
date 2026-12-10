"""Twin controller: the digital twin decides when to water.

The twin (twin/model.py) is fitted on the soil's recent pump-free drying curve and used to
FORECAST moisture. The controller turns that forecast into a decision:

    water now  if moisture is already below LOW,
               or the twin forecasts it will fall below LOW within the horizon;
    keep going (in short bursts, with a soak pause) until moisture reaches HIGH.

Safety: this module only produces a decision ("pump N seconds" or "hold"). The ESP32 firmware
still enforces its own limits (single run, pump time per hour) and stops each burst by itself,
so a crashed laptop can never leave the pump running.
If the twin cannot be fitted yet, it falls back to the plain LOW/HIGH rule and says so.
"""
import sys
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import model  # noqa: E402


@dataclass
class Params:
    low: float = 35.0          # start watering below this (match LOW_PCT in the sketch)
    high: float = 55.0         # stop watering at or above this (match HIGH_PCT)
    horizon_h: float = 1.0     # how far ahead the twin looks
    burst_s: int = 5           # seconds of pumping per burst
    soak_s: int = 60           # pause between bursts so water reaches the sensor
    max_s_per_hour: int = 60   # same cap as the firmware
    settle_s: int = 300        # ignore this long after the last pump burst when fitting
    min_fit_rows: int = 10
    min_fit_minutes: float = 20.0
    stale_s: int = 30          # refuse to act on data older than this


def dry_segment(df, settle_s):
    """Rows since the last pump activity (plus a settling time): the twin fits drying only."""
    active = (df["pump_on"] == 1) | (df["pump_total_s"].diff().fillna(0) > 0)
    if active.any():
        t = df.loc[active, "laptop_time"].iloc[-1] + timedelta(seconds=settle_s)
        return df[df["laptop_time"] >= t]
    return df


class TwinController:
    def __init__(self, params=None):
        self.p = params or Params()
        self.watering = False
        self.sent = []  # (time, seconds) of pump commands issued

    def forecast(self, df):
        """Return (k, floor, note). k is None if the twin cannot be fitted yet."""
        seg = dry_segment(df, self.p.settle_s)
        minutes = 0.0
        if len(seg) > 1:
            minutes = (seg["laptop_time"].iloc[-1] - seg["laptop_time"].iloc[0]).total_seconds() / 60
        if len(seg) < self.p.min_fit_rows or minutes < self.p.min_fit_minutes:
            return None, None, (f"twin not ready: needs {self.p.min_fit_minutes:.0f} min of pump-free "
                                f"data, has {minutes:.0f} min")
        try:
            k, floor = model.fit_drying(seg)
        except ValueError as err:
            return None, None, f"twin not ready: {err}"
        return k, floor, "twin fitted"

    def step(self, df, now):
        """Look at the logged data and decide. df comes from rig_data.load_rig_csv."""
        p = self.p
        last = df.iloc[-1]
        m = float(last["moisture_pct"])
        out = dict(time=now.isoformat(timespec="seconds"), moisture=round(m, 1), predicted=np.nan,
                   k=np.nan, floor=np.nan, watering=self.watering, action="hold", seconds=0, reason="")

        age = (now - last["laptop_time"]).total_seconds()
        if age > p.stale_s:
            out["reason"] = f"newest reading is {age:.0f} s old: not acting"
            return out

        k, floor, note = self.forecast(df)
        if k is not None:
            out["k"], out["floor"] = round(k, 3), round(floor, 1)
            out["predicted"] = round(model.predict_at(m, p.horizon_h, k, floor), 1)

        why = ""
        if m >= p.high:
            self.watering = False
        elif m < p.low:
            self.watering, why = True, f"moisture {m:.1f}% is below {p.low:.0f}%"
        elif not self.watering and k is not None and out["predicted"] < p.low:
            self.watering = True
            why = f"twin forecasts {out['predicted']:.1f}% in {p.horizon_h:g} h (below {p.low:.0f}%)"
        out["watering"] = self.watering

        if not self.watering:
            out["reason"] = f"moisture OK; {note}" + (f"; forecast {out['predicted']:.1f}% in {p.horizon_h:g} h" if k is not None else "")
            return out

        recent = [s for t, s in self.sent if (now - t).total_seconds() < 3600]
        last_sent = max((t for t, _ in self.sent), default=None)
        if last["pump_on"] == 1:
            out["reason"] = "pump is running"
        elif last_sent and (now - last_sent).total_seconds() < p.soak_s:
            out["reason"] = "soaking: waiting for water to reach the sensor"
        elif sum(recent) + p.burst_s > p.max_s_per_hour:
            out["reason"] = "hourly pump budget used up"
        else:
            out["action"], out["seconds"] = "pump", p.burst_s
            out["reason"] = (why or "still below upper threshold") + f"; {note}"
            self.sent.append((now, p.burst_s))
        return out
