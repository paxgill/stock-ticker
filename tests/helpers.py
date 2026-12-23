import numpy as np
import pandas as pd


def bars(closes, start="2021-01-04", spread=0.01, volume=1e6, end=None):
    """Daily bars that open at the previous close"""
    closes = pd.Series(closes, dtype=float)
    index = (pd.bdate_range(end=end, periods=len(closes)) if end is not None
             else pd.bdate_range(start, periods=len(closes)))
    opens = closes.shift(1).fillna(closes.iloc[0])
    return pd.DataFrame({
        "Open": opens.values, "High": np.maximum(opens, closes).values * (1 + spread),
        "Low": np.minimum(opens, closes).values * (1 - spread), "Close": closes.values,
        "Volume": np.full(len(closes), float(volume))}, index=index)


def wavy(n=760, seed=7):
    """An uptrend with pullbacks, so the engine buys and sells"""
    rng = np.random.default_rng(seed)
    return 50 + np.linspace(0, 60, n) + 6 * np.sin(np.arange(n) / 25.0) + np.cumsum(rng.normal(0, 0.3, n))
