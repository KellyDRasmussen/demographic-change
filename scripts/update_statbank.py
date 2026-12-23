#!/usr/bin/env python3
"""Fetch working-age population by citizenship for every Danish kommune from
Statistics Denmark (StatBank table FOLK1D) and write the data behind explorer.html.

Standard library only, so it runs in CI with no installs:

    python scripts/update_statbank.py

Writes (deterministically, so a run with no new data changes nothing):
    data/denmark_q3.json            -- compact data the explorer page loads
    data/denmark_working_age_q3.csv -- the same figures in long format

Definitions match the original notebooks (change.ipynb / forandring.ipynb):
    working age  = ages 18-66, summed from single-year ages
    snapshot     = Q3 of each year (population on 1 July)
    Danish       = Danish citizens; Foreign = foreign citizens
    % foreign    = foreign citizens as % of the working-age population
"""
from __future__ import annotations

import csv
import io
import json
import sys
import time
import urllib.request
from collections import defaultdict
from pathlib import Path

API = "https://api.statbank.dk/v1"
TABLE = "FOLK1D"
AGE_MIN, AGE_MAX = 18, 66

ROOT = Path(__file__).resolve().parent.parent
GEOJSON = ROOT / "raw" / "cleaned_kommune_copenhagen.geojson"
OUT_JSON = ROOT / "data" / "denmark_q3.json"
OUT_CSV = ROOT / "data" / "denmark_working_age_q3.csv"

# StatBank's English kommune names -> the label_dk names used by the map geojson
NAME_FIXES = {
    "Aarhus": "Århus",
    "Brønderslev": "Brønderslev-Dronninglund",
    "Vesthimmerlands": "Vesthimmerland",
}


def _request(url: str, body: dict | None = None) -> bytes:
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, data, headers)
            with urllib.request.urlopen(req, timeout=120) as r:
                return r.read()
        except Exception as e:  # network hiccups: retry with backoff
            if attempt == 3:
                raise
            print(f"Request failed ({e}); retrying...", file=sys.stderr)
            time.sleep(5 * (attempt + 1))
    raise AssertionError("unreachable")


def table_info() -> dict:
    return json.loads(_request(f"{API}/tableinfo/{TABLE}?format=JSON&lang=en"))


def fetch(variables: dict[str, list[str]]) -> list[dict]:
    body = {
        "table": TABLE,
        "format": "BULK",
        "lang": "en",
        "valuePresentation": "Code",
        "variables": [{"code": k, "values": v} for k, v in variables.items()],
    }
    text = _request(f"{API}/data", body).decode("utf-8-sig")
    return list(csv.DictReader(io.StringIO(text), delimiter=";"))


def main() -> int:
    info = table_info()
    var = {v["id"]: v for v in info["variables"]}
    q3_periods = [t["id"] for t in var["Tid"]["values"] if t["id"].endswith("K3")]
    years = [int(p[:4]) for p in q3_periods]

    geo_names = {f["properties"]["label_dk"].strip()
                 for f in json.loads(GEOJSON.read_text(encoding="utf-8"))["features"]}
    code_to_name = {}
    for v in var["OMRÅDE"]["values"]:
        name = NAME_FIXES.get(v["text"], v["text"])
        if name in geo_names:
            code_to_name[v["id"]] = name
    missing = geo_names - set(code_to_name.values())
    if missing:
        print(f"ERROR: no StatBank region for map kommuner: {sorted(missing)}. "
              "Add them to NAME_FIXES.", file=sys.stderr)
        return 1
    codes = sorted(code_to_name)

    # Working-age population by citizenship (single years, summed below)
    work = defaultdict(int)  # (name, "DANSK"/"UDLAND", year) -> count
    for r in fetch({"OMRÅDE": codes, "KØN": ["TOT"],
                    "ALDER": [str(a) for a in range(AGE_MIN, AGE_MAX + 1)],
                    "STATSB": ["DANSK", "UDLAND"], "Tid": q3_periods}):
        work[(code_to_name[r["OMRÅDE"]], r["STATSB"], int(r["TID"][:4]))] += int(r["INDHOLD"])

    names = sorted(code_to_name.values())
    kommuner = {}
    rows = []
    for n in names:
        dk = [work[(n, "DANSK", y)] for y in years]
        fo = [work[(n, "UDLAND", y)] for y in years]
        kommuner[n] = {"danish": dk, "foreign": fo}
        rows += [[n, y, d, f, d + f, round(100 * f / (d + f), 2) if d + f else ""]
                 for y, d, f in zip(years, dk, fo)]

    if sum(kommuner[n]["danish"][-1] for n in names) == 0:
        print("ERROR: latest year came back empty; not writing.", file=sys.stderr)
        return 1

    payload = {
        "source": f"Statistics Denmark, StatBank table {TABLE}",
        "source_url": f"https://www.statbank.dk/{TABLE}",
        "ages": [AGE_MIN, AGE_MAX],
        "quarter": "Q3",
        "years": years,
        "kommuner": kommuner,
    }
    OUT_JSON.parent.mkdir(exist_ok=True)
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n",
                        encoding="utf-8")
    with OUT_CSV.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Kommune", "Year", "Danish_18_66", "Foreign_18_66", "Total_18_66",
                    "Pct_foreign_18_66"])
        w.writerows(rows)
    print(f"Wrote {len(names)} kommuner, years {years[0]}-{years[-1]} "
          f"-> {OUT_JSON.relative_to(ROOT)}, {OUT_CSV.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
