"""Build the price-data files for the hosted Specials Planner page.

Downloads the Woolworths price history published by hotprices.org, works out
each product's special pattern, and writes compact JSON files that the page
loads:

    <out>/data/meta.json        data date, version, counts, categories
    <out>/data/products.json    one row per product (current price + special stats)
    <out>/data/h/00.json..31    price history + specials, sharded by product id % 32

Usage:
    python build_data.py --out <folder>            (downloads from hotprices.org)
    python build_data.py --out <folder> --input woolies.json.gz
Standard library only. Self-contained: needs categories.json next to it.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import os
import urllib.request
from datetime import date, datetime, timezone
from statistics import median, pstdev

SOURCE_URL = "https://hotprices.org/data/latest-canonical.woolies.compressed.json.gz"
USER_AGENT = "specials-planner/1.0 (personal use; daily build)"
SHARDS = 32

REF_WINDOW = 56          # days either side used to find the regular price
MAX_SALE_DAYS = 42       # a cheaper price lasting longer than this is a price change
ANALYSIS_DAYS = 365      # sale statistics use the last year
REGULAR_LOOKBACK = 120   # regular price = most common non-special price in this window
MIN_HISTORY_DAYS = 60    # below this we don't claim a pattern
HALF_PRICE = 0.45
THRESHOLD = 0.10         # a special is at least 10% below the regular price

UNIT_LABEL = {"g": ("100g", 100), "ml": ("100ml", 100), "cm": ("m", 100), "ea": ("each", 1)}


def percentile(values, q):
    v = sorted(values)
    k = (len(v) - 1) * q
    lo, hi = math.floor(k), math.ceil(k)
    return v[lo] + (v[hi] - v[lo]) * (k - lo)


def build_segments(price_history, today):
    """Change points -> [(start_ordinal, end_ordinal_exclusive, price)], oldest first."""
    by_day = {}
    for h in price_history:  # newest first in the file; keep the first seen per day
        d = date.fromisoformat(h["date"]).toordinal()
        if d not in by_day and h.get("price") is not None:
            by_day[d] = float(h["price"])
    segs = []
    for d in sorted(d for d in by_day if d <= today):
        p = by_day[d]
        if segs and abs(segs[-1][2] - p) < 1e-9:
            continue
        if segs:
            segs[-1][1] = d
        segs.append([d, today + 1, p])
    return [tuple(s) for s in segs]


def analyse(segs, today, threshold=THRESHOLD):
    first_seen = segs[0][0]
    segs = [s for s in segs if s[1] > today - ANALYSIS_DAYS - REF_WINDOW]
    n = len(segs)
    refs = []
    for i, (s, e, p) in enumerate(segs):
        a, b, m = s - REF_WINDOW, e + REF_WINDOW, p
        j = i - 1
        while j >= 0 and segs[j][1] > a:
            m = max(m, segs[j][2]); j -= 1
        j = i + 1
        while j < n and segs[j][0] < b:
            m = max(m, segs[j][2]); j += 1
        refs.append(m)
    sale = [p <= (1 - threshold) * r + 1e-9 for (_, _, p), r in zip(segs, refs)]

    episodes = []
    i = 0
    while i < n:
        if not sale[i]:
            i += 1
            continue
        j = i
        while j + 1 < n and sale[j + 1]:
            j += 1
        start, end = segs[i][0], segs[j][1]
        if end - start > MAX_SALE_DAYS:
            for k in range(i, j + 1):
                sale[k] = False
        else:
            min_price = min(segs[k][2] for k in range(i, j + 1))
            ref = max(refs[k] for k in range(i, j + 1))
            episodes.append({"start": start, "end": end, "price": min_price,
                             "discount": 1 - min_price / ref, "ongoing": end == today + 1})
        i = j + 1

    window_start = today - ANALYSIS_DAYS + 1
    episodes = [ep for ep in episodes if ep["start"] >= window_start]
    history_days = today - max(first_seen, window_start) + 1

    reg_from = today - REGULAR_LOOKBACK + 1
    weights = {}
    for (s, e, p), is_sale in zip(segs, sale):
        overlap = min(e, today + 1) - max(s, reg_from)
        if overlap > 0 and not is_sale:
            weights[p] = weights.get(p, 0) + overlap
    current = segs[-1][2]
    regular = max(weights.items(), key=lambda kv: (kv[1], kv[0]))[0] if weights else refs[-1]

    on_sale = bool(sale[-1]) and current < regular - 1e-9
    current_ep = episodes[-1] if on_sale and episodes and episodes[-1]["ongoing"] else None
    if current_ep is None:
        on_sale = False

    starts = [ep["start"] for ep in episodes]
    gaps = [b - a for a, b in zip(starts, starts[1:])]
    completed = [ep["end"] - ep["start"] for ep in episodes if not ep["ongoing"]]
    typical_duration = round(median(completed)) if completed else 7
    median_gap = round(median(gaps)) if gaps else None
    p80_gap = round(percentile(gaps, 0.8)) if gaps else None
    if len(episodes) >= 4 and gaps and pstdev(gaps) / (sum(gaps) / len(gaps)) <= 0.6:
        confidence = "h"
    elif len(episodes) >= 3:
        confidence = "m"
    elif len(episodes) == 2:
        confidence = "l"
    else:
        confidence = None
    if history_days < MIN_HISTORY_DAYS:
        confidence = None
    next_sale = starts[-1] + median_gap if (median_gap and confidence) else None

    window_prices = [p for (s, e, p) in segs if e > window_start]
    sale_prices = [ep["price"] for ep in episodes]
    discounts = [ep["discount"] for ep in episodes]
    est_end = None
    if current_ep:
        days_to_tue = (1 - date.fromordinal(today).weekday()) % 7
        est_end = max(current_ep["start"] + typical_duration - 1, today + days_to_tue)

    return {
        "firstSeen": first_seen,
        "historyDays": history_days,
        "regular": round(regular, 2),
        "onSale": on_sale,
        "discount": round(1 - current / regular, 3) if on_sale else 0,
        "saleStart": current_ep["start"] if current_ep else None,
        "saleEndEst": est_end,
        "salesPerYear": round(len(episodes) * 365 / max(history_days, 1), 1) if history_days >= MIN_HISTORY_DAYS else None,
        "saleCount": len(episodes),
        "halfPriceCount": sum(1 for d in discounts if d >= HALF_PRICE),
        "medianGap": median_gap,
        "p80Gap": p80_gap,
        "typicalSalePrice": round(median(sale_prices), 2) if sale_prices else None,
        "typicalDiscount": round(median(discounts), 3) if discounts else None,
        "lowest12m": round(min(window_prices), 2) if window_prices else None,
        "lastSaleStart": starts[-1] if starts else None,
        "nextSale": next_sale,
        "confidence": confidence,
        "_episodes": episodes,
    }


def size_label(unit, qty):
    if not unit or not qty:
        return ""
    if unit == "ea":
        return f"{qty:g} pack" if qty > 1 else ""
    if unit in ("g", "ml") and qty >= 1000:
        return f"{qty / 1000:g}{'kg' if unit == 'g' else 'L'}"
    return f"{qty:g}{unit}"


def unit_price(price, unit, qty):
    if not price or not unit or not qty or unit not in UNIT_LABEL:
        return None, None
    label, per = UNIT_LABEL[unit]
    return round(price / qty * per, 2), label


FIELDS = ["id", "name", "size", "cat", "price", "regular", "unitPrice", "unitLabel", "onSale", "discount",
          "saleStart", "saleEndEst", "salesPerYear", "saleCount", "halfPriceCount", "medianGap", "p80Gap",
          "typicalSalePrice", "typicalDiscount", "lowest12m", "lastSaleStart", "nextSale", "confidence",
          "historyDays", "firstSeen"]
DATE_FIELDS = ["saleStart", "saleEndEst", "lastSaleStart", "nextSale", "firstSeen"]


def write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
    return os.path.getsize(path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, help="folder to write data/ into")
    ap.add_argument("--input", help="use a local latest-canonical .json.gz instead of downloading")
    args = ap.parse_args()

    if args.input:
        with open(args.input, "rb") as f:
            body = f.read()
    else:
        req = urllib.request.Request(SOURCE_URL, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=120) as r:
            body = r.read()
    raw = json.loads(gzip.decompress(body))
    if not isinstance(raw, list) or len(raw) < 1000:
        raise SystemExit(f"Downloaded data looks wrong ({len(raw) if isinstance(raw, list) else 'not a list'} products)")

    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, "categories.json"), encoding="utf-8") as f:
        categories = [g for g in json.load(f) if g["name"] != "Unknown"]

    today = max(date.fromisoformat(h["date"]).toordinal() for p in raw for h in p.get("priceHistory") or [])
    rows, shards, on_sale = [], [dict() for _ in range(SHARDS)], 0
    for p in raw:
        segs = build_segments(p.get("priceHistory") or [], today)
        if not segs:
            continue
        st = analyse(segs, today)
        eps = st.pop("_episodes")
        price = float(p["price"]) if p.get("price") is not None else segs[-1][2]
        up, up_label = unit_price(price, p.get("unit"), p.get("quantity"))
        pid = int(p["id"])
        rec = {"id": pid, "name": p["name"], "size": size_label(p.get("unit"), p.get("quantity")),
               "cat": p.get("category"), "price": round(price, 2), "unitPrice": up, "unitLabel": up_label, **st}
        rec["onSale"] = 1 if st["onSale"] else 0
        for k in DATE_FIELDS:  # dates as day offsets from the data date
            rec[k] = None if rec[k] is None else rec[k] - today
        rows.append([rec[k] for k in FIELDS])
        on_sale += rec["onSale"]
        shards[pid % SHARDS][str(pid)] = {
            "h": [[s - today, round(price_, 2)] for s, _, price_ in segs],
            "e": [[ep["start"] - today, ep["end"] - 1 - today, round(ep["price"], 2), round(ep["discount"], 3)] for ep in eps],
        }
    rows.sort(key=lambda r: r[1].lower())

    data_date = date.fromordinal(today).isoformat()
    out = os.path.join(args.out, "data")
    sizes = {"products.json": write_json(os.path.join(out, "products.json"),
                                         {"dataDate": data_date, "fields": FIELDS, "dateFields": DATE_FIELDS, "rows": rows})}
    for i, shard in enumerate(shards):
        sizes[f"h/{i:02d}.json"] = write_json(os.path.join(out, "h", f"{i:02d}.json"), shard)
    version = hashlib.sha1(body).hexdigest()[:12]
    meta = {"version": version, "dataDate": data_date, "builtAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "productCount": len(rows), "onSaleCount": on_sale, "shards": SHARDS, "categories": categories,
            "source": "hotprices.org (Woolworths online prices)"}
    sizes["meta.json"] = write_json(os.path.join(out, "meta.json"), meta)
    total = sum(sizes.values())
    print(f"Built data for {data_date}: {len(rows)} products, {on_sale} on special, version {version}")
    print(f"products.json {sizes['products.json'] / 1e6:.2f} MB, history shards {sum(v for k, v in sizes.items() if k.startswith('h/')) / 1e6:.2f} MB, total {total / 1e6:.2f} MB")
    print("Files:", ", ".join(["data/meta.json", "data/products.json"] + [f"data/h/{i:02d}.json" for i in range(SHARDS)]))


if __name__ == "__main__":
    main()
