#!/usr/bin/env python3
"""One-off: make a light, browser-ready copy of the kommune map for explorer.html.

    python scripts/slim_geojson.py

Reads raw/cleaned_kommune_copenhagen.geojson (lon/lat) and writes
data/kommuner.geojson with coordinates pre-projected to a flat plane
(x = lon * cos(56°), y = lat) and rounded to ~10 m. The page draws it with
d3.geoIdentity, so ring winding order does not matter. Only needs re-running
if the source map changes.
"""
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "raw" / "cleaned_kommune_copenhagen.geojson"
OUT = ROOT / "data" / "kommuner.geojson"
K = math.cos(math.radians(56))


def proj(ring):
    out = []
    for lon, lat, *_ in ring:
        p = [round(lon * K, 4), round(lat, 4)]
        if not out or out[-1] != p:  # drop points that collapse together
            out.append(p)
    return out


def main():
    src = json.loads(SRC.read_text(encoding="utf-8"))
    feats = []
    for f in src["features"]:
        g = f["geometry"]
        if g["type"] == "Polygon":
            polys = [g["coordinates"]]
        elif g["type"] == "MultiPolygon":
            polys = g["coordinates"]
        else:
            continue
        for poly in polys:
            rings = [r for r in (proj(r) for r in poly) if len(r) >= 4]
            if rings:
                feats.append({"name": f["properties"]["label_dk"].strip(), "rings": rings})
    # merge pieces back into one MultiPolygon per kommune
    by_name = {}
    for f in feats:
        by_name.setdefault(f["name"], []).append(f["rings"])
    out = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"name": n},
         "geometry": {"type": "MultiPolygon", "coordinates": polys}}
        for n, polys in sorted(by_name.items())]}
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Wrote {len(by_name)} kommuner -> {OUT.relative_to(ROOT)} ({OUT.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
