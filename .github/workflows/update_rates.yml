#!/usr/bin/env python3
"""
Automated fetcher for CBE, U.S. Fed (FOMC), and ECB rates.
Uses Python standard library only (zero pip dependencies).
Runs on GitHub Actions to refresh data/latest_rates.json.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import json
import re
import urllib.error
import urllib.request
from pathlib import Path

DATA_PATH = Path(__file__).resolve().parent.parent / "data" / "latest_rates.json"
USER_AGENT = "Mozilla/5.0 (compatible; MonetaryPolicyTracker/1.0)"


def fetch_text(url: str, timeout: int = 20) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def fetch_fred_latest(series_id: str) -> str | None:
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"
    text = fetch_text(url)
    rows = list(csv.reader(io.StringIO(text)))
    for row in reversed(rows[1:]):
        if len(row) >= 2 and row[1] not in ("", "."):
            val = float(row[1])
            return f"{val:.2f}%"
    return None


def fetch_ecb_latest(key: str) -> str | None:
    url = f"https://data-api.ecb.europa.eu/service/data/FM/{key}?lastNObservations=1&format=csvdata"
    text = fetch_text(url)
    rows = list(csv.DictReader(io.StringIO(text)))
    if not rows:
        return None
    obs = rows[-1].get("OBS_VALUE")
    if obs in (None, "", "."):
        return None
    return f"{float(obs):.2f}%"


def fetch_te_rate(country_slug: str, min_val: float = 0.0, max_val: float = 40.0) -> str | None:
    """Strict check of Trading Economics page; returns None if ambiguous or out of range."""
    url = f"https://tradingeconomics.com/{country_slug}/interest-rate"
    html = fetch_text(url)
    # Match only the explicit summary headline for the benchmark policy interest rate
    patterns = [
        r'interest rate in ' + re.escape(country_slug.replace('-', ' ')) + r'[^0-9]{0,60}(\d{1,2}\.\d{1,2})\s*(?:percent|%)',
        r'benchmark interest rate[^0-9]{0,40}(\d{1,2}\.\d{1,2})\s*(?:percent|%)',
    ]
    for pat in patterns:
        match = re.search(pat, html, flags=re.IGNORECASE)
        if match:
            val = float(match.group(1))
            if min_val <= val <= max_val:
                return f"{val:.2f}%"
    return None


def main() -> None:
    if DATA_PATH.exists():
        data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    else:
        data = {"current_rates": {"cbe": {}, "fed": {}, "ecb": {}}, "checks": {}}

    checks = data.setdefault("checks", {})
    rates = data.setdefault("current_rates", {"cbe": {}, "fed": {}, "ecb": {}})
    before_rates = json.dumps(rates, sort_keys=True, ensure_ascii=False)

    # 1. U.S. Federal Reserve (FRED official open CSV)
    try:
        upper = fetch_fred_latest("DFEDTARU")
        lower = fetch_fred_latest("DFEDTARL")
        if upper and lower:
            rates["fed"]["upper"] = upper
            rates["fed"]["lower"] = lower
            rates["fed"]["target_range"] = f"{lower}–{upper}"
            rates["fed"]["status"] = "auto_updated"
            checks["fred_fed"] = "ok"
        else:
            checks["fred_fed"] = "empty"
    except (urllib.error.URLError, ValueError, TimeoutError):
        checks["fred_fed"] = "fetch_failed"

    # 2. European Central Bank (Official ECB Data Portal API)
    try:
        dep = fetch_ecb_latest("D.U2.EUR.4F.KR.DFR.LEV")
        mro = fetch_ecb_latest("D.U2.EUR.4F.KR.MRR_FR.LEV")
        if dep or mro:
            if dep:
                rates["ecb"]["deposit_facility"] = dep
            if mro:
                rates["ecb"]["main_refinancing"] = mro
            rates["ecb"]["status"] = "auto_updated"
            checks["ecb_api"] = "ok"
        else:
            checks["ecb_api"] = "empty"
    except (urllib.error.URLError, ValueError, TimeoutError):
        checks["ecb_api"] = "fetch_failed"

    # 3. Trading Economics (strict guard: never overwrite CBE with random unrelated numbers)
    try:
        eg = fetch_te_rate("egypt", min_val=10.0, max_val=35.0)
        if eg:
            rates["cbe"]["deposit"] = eg
            rates["cbe"]["status"] = "auto_updated"
            checks["tradingeconomics_eg"] = "ok"
        else:
            checks["tradingeconomics_eg"] = "manual_check_required"
    except (urllib.error.URLError, ValueError, TimeoutError):
        checks["tradingeconomics_eg"] = "blocked_or_unavailable"

    for key, slug in [("tradingeconomics_us", "united-states"), ("tradingeconomics_ea", "euro-area")]:
        try:
            val = fetch_te_rate(slug)
            checks[key] = "ok" if val else "manual_check_required"
        except (urllib.error.URLError, ValueError, TimeoutError):
            checks[key] = "blocked_or_unavailable"

    checks["cme_fedwatch"] = "manual_check_required"
    checks["fitch_bmi"] = "manual_check_required"

    after_rates = json.dumps(rates, sort_keys=True, ensure_ascii=False)
    if after_rates == before_rates:
        print("No actual rate change detected; skipping file write to avoid empty commits.")
        return

    data["last_updated_utc"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    DATA_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Rate changed! Updated {DATA_PATH} at {data['last_updated_utc']}")


if __name__ == "__main__":
    main()
