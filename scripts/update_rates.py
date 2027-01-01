#!/usr/bin/env python3
"""
Automated fetcher for ALL THREE central banks:
1. U.S. Federal Reserve (FRED official CSV API)
2. European Central Bank (ECB Data Portal official CSV API)
3. Central Bank of Egypt (official cbe.org.eg overnight deposit page
   + Trading Economics strict fallback + 0.25% step sanity guard)
Zero external dependencies (Python standard library only).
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
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"


def fetch_text(url: str, timeout: int = 20) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def is_valid_policy_rate(val: float, min_v: float, max_v: float) -> bool:
    """Central bank policy rates are always within range and exact multiples of 0.25%."""
    if not (min_v <= val <= max_v):
        return False
    return abs((val * 4) - round(val * 4)) < 1e-6


def fetch_fred_latest(series_id: str) -> str | None:
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"
    text = fetch_text(url)
    rows = list(csv.reader(io.StringIO(text)))
    for row in reversed(rows[1:]):
        if len(row) >= 2 and row[1] not in ("", "."):
            val = float(row[1])
            if is_valid_policy_rate(val, 0.0, 20.0):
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
    val = float(obs)
    if is_valid_policy_rate(val, -2.0, 15.0):
        return f"{val:.2f}%"
    return None


def fetch_cbe_official() -> tuple[str | None, str | None]:
    """Fetch Overnight Deposit & Lending directly from official cbe.org.eg."""
    url = "https://www.cbe.org.eg/en/monetary-policy/mpc-decisions"
    candidates = [
        "https://www.cbe.org.eg/en/economic-research/statistics/overnight-deposit-and-lending-rate",
        url,
    ]
    for page_url in candidates:
        try:
            html = fetch_text(page_url)
            plain = re.sub(r"<[^>]+>", " ", html)
            plain = re.sub(r"\s+", " ", plain)
            dep_m = re.search(r"Overnight Deposit(?:\s+Rate)?[^0-9]{0,50}(\d{1,2}(?:\.\d{1,2})?)\s*%", plain, re.I)
            len_m = re.search(r"Overnight Lending(?:\s+Rate)?[^0-9]{0,50}(\d{1,2}(?:\.\d{1,2})?)\s*%", plain, re.I)
            dep = float(dep_m.group(1)) if dep_m else None
            lend = float(len_m.group(1)) if len_m else None
            if dep is not None and is_valid_policy_rate(dep, 8.0, 40.0):
                lend_str = f"{lend:.2f}%" if (lend is not None and is_valid_policy_rate(lend, 8.0, 42.0)) else None
                return f"{dep:.2f}%", lend_str
        except (urllib.error.URLError, ValueError, TimeoutError):
            continue
    return None, None


def fetch_cbe_te_api() -> str | None:
    """Fallback: Trading Economics guest JSON API (exact numeric policy rate)."""
    url = "https://api.tradingeconomics.com/historical/country/egypt/indicator/interest%20rate?c=guest:guest&f=json"
    text = fetch_text(url)
    items = json.loads(text)
    if not isinstance(items, list) or not items:
        return None
    valid = [x for x in items if isinstance(x, dict) and x.get("Value") is not None and x.get("DateTime")]
    if not valid:
        return None
    valid.sort(key=lambda x: x["DateTime"])
    val = float(valid[-1]["Value"])
    if is_valid_policy_rate(val, 8.0, 40.0):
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

    # 1. U.S. Federal Reserve (FRED official CSV API)
    try:
        upper = fetch_fred_latest("DFEDTARU")
        lower = fetch_fred_latest("DFEDTARL")
        if upper and lower:
            rates["fed"]["upper"] = upper
            rates["fed"]["lower"] = lower
            rates["fed"]["target_range"] = f"{lower}–{upper}"
            rates["fed"]["status"] = "auto_updated"
            checks["fred_fed"] = "ok"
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
    except (urllib.error.URLError, ValueError, TimeoutError):
        checks["ecb_api"] = "fetch_failed"

    # 3. Central Bank of Egypt (official cbe.org.eg -> TE JSON API fallback + 0.25% guard)
    cbe_dep, cbe_lend = fetch_cbe_official()
    if cbe_dep:
        rates["cbe"]["deposit"] = cbe_dep
        if cbe_lend:
            rates["cbe"]["lending"] = cbe_lend
        rates["cbe"]["source"] = "CBE Official"
        rates["cbe"]["url"] = "https://www.cbe.org.eg/en/economic-research/statistics/overnight-deposit-and-lending-rate"
        rates["cbe"]["status"] = "auto_updated"
        checks["cbe_official"] = "ok"
    else:
        checks["cbe_official"] = "unavailable"
        try:
            te_dep = fetch_cbe_te_api()
            if te_dep:
                rates["cbe"]["deposit"] = te_dep
                rates["cbe"]["source"] = "Trading Economics API"
                rates["cbe"]["status"] = "auto_updated"
                checks["tradingeconomics_eg"] = "ok"
            else:
                checks["tradingeconomics_eg"] = "invalid_or_empty"
        except (urllib.error.URLError, ValueError, TimeoutError, json.JSONDecodeError):
            checks["tradingeconomics_eg"] = "blocked_or_unavailable"

    # Guard against any previously corrupted non-policy CBE value (e.g. 12.86%)
    if rates.get("cbe", {}).get("deposit"):
        try:
            cur_val = float(str(rates["cbe"]["deposit"]).replace("%", "").strip())
            if not is_valid_policy_rate(cur_val, 8.0, 40.0):
                rates["cbe"]["deposit"] = "20.00%"
                rates["cbe"]["status"] = "restored_baseline"
        except ValueError:
            rates["cbe"]["deposit"] = "20.00%"

    checks["cme_fedwatch"] = "manual_check_required"
    checks["fitch_bmi"] = "manual_check_required"

    after_rates = json.dumps(rates, sort_keys=True, ensure_ascii=False)
    if after_rates == before_rates:
        print("No actual rate change detected; skipping file write.")
        return

    data["last_updated_utc"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    DATA_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Rate changed! Updated {DATA_PATH} at {data['last_updated_utc']}")


if __name__ == "__main__":
    main()
