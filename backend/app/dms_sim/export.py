"""Parquet + CSV exports, manifest with file hashes, batch record."""
import hashlib
import json
from datetime import datetime
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from decimal import Decimal

from .batch import MONEY

DEC = pa.decimal128(14, 2)
INT_COLS = {"deals": ["credit_score", "model_year", "odometer", "gvwr_lbs", "warranty_basic_remaining_months", "warranty_basic_remaining_miles",
                      "term_months", "event_count"],
            "products": ["term_months", "term_miles", "added_seq", "vsc_overlap_months"],
            "events": ["seq"], "labels": ["planted_seq"]}
BOOL_COLS = {"products": ["offered", "sold", "added_after_terms_accepted"]}
RATE3 = {"deals": ["buy_rate", "dealer_markup_pts", "apr"]}


def _arrow(df: pd.DataFrame, name: str) -> pa.Table:
    arrays = {}
    for c in df.columns:
        col = df[c].tolist()
        if c in MONEY.get(name, []):
            arrays[c] = pa.array([None if v is None or (isinstance(v, float) and v != v) else Decimal(str(v)) for v in col], type=DEC)
        elif c in INT_COLS.get(name, []):
            arrays[c] = pa.array([None if v is None or (isinstance(v, float) and v != v) else int(v) for v in col], type=pa.int64())
        elif c in BOOL_COLS.get(name, []):
            arrays[c] = pa.array([None if v is None else bool(v) for v in col], type=pa.bool_())
        elif c in RATE3.get(name, []) or c == "ltv":
            arrays[c] = pa.array([None if v is None or (isinstance(v, float) and v != v) else float(v) for v in col], type=pa.float64())
        else:
            arrays[c] = pa.array([None if v is None or (isinstance(v, float) and v != v) else v for v in col])
    return pa.table(arrays)


def _csv(df: pd.DataFrame, path: Path, name: str):
    out = df.copy()
    isna = lambda v: v is None or v is pd.NA or (isinstance(v, float) and v != v)
    for c in MONEY.get(name, []):
        out[c] = out[c].map(lambda v: None if isna(v) else f"{Decimal(str(v)):.2f}")
    for c in RATE3.get(name, []):
        out[c] = out[c].map(lambda v: None if isna(v) else f"{float(v):.3f}")
    if "ltv" in out:
        out["ltv"] = out["ltv"].map(lambda v: None if isna(v) else f"{float(v):.4f}")
    for c in INT_COLS.get(name, []):
        out[c] = pd.array([None if isna(v) else int(v) for v in out[c].tolist()], dtype="Int64")
    out.to_csv(path, index=False, lineterminator="\n")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def write_batch(root: Path, batch_id: str, seed: int, n: int, deal_start: int, tables: dict, cfg: dict):
    out = Path(root) / "data" / "exports" / batch_id
    out.mkdir(parents=True, exist_ok=True)
    names = dict(deals="deals", products="deal_products", events="deal_events", labels="labels")
    files = {}
    for key, fname in names.items():
        df = tables[key]
        _csv(df, out / f"{fname}.csv", key)
        pq.write_table(_arrow(df, key), out / f"{fname}.parquet", compression="snappy")
        files[f"{fname}.csv"] = sha256(out / f"{fname}.csv")
        files[f"{fname}.parquet"] = sha256(out / f"{fname}.parquet")
    for ref in ("dealers", "lenders", "product_catalog", "vehicle_catalog"):
        src = Path(root) / "data" / "reference" / f"{ref}.csv"
        (out / f"{ref}.csv").write_bytes(src.read_bytes())
        files[f"{ref}.csv"] = sha256(out / f"{ref}.csv")
    manifest = dict(batch_id=batch_id, seed=seed, deals=n, deal_number_start=deal_start,
                    events=int(len(tables["events"])), products=int(len(tables["products"])), labels=int(len(tables["labels"])),
                    generator_version="1.0.0", file_sha256=files)
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True))
    return out
