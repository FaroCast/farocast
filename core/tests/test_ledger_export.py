"""Settings > Export records as CSV writes every ledger table as a CSV file (Dan, 2026-12-09). No model, no browser, no network.

Run: python -m pytest core/tests/test_ledger_export.py
"""
from __future__ import annotations

import csv
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "core"), str(ROOT / "shared")]

from fastapi.testclient import TestClient  # noqa: E402

from db import ledger  # noqa: E402
from studio_api import app as A  # noqa: E402

client = TestClient(A.app)


def test_export_writes_one_csv_per_table():
    with A.db() as s:
        s.add(ledger.Topic(slug="ledger-export-test", title="Ledger export test", status="draft")); s.commit()
    r = client.post("/api/ledger/export")
    assert r.status_code == 200, r.text
    out = pathlib.Path(r.json()["folder"])
    assert (out / "topics.csv").exists() and (out / "audit_events.csv").exists()
    rows = list(csv.DictReader((out / "topics.csv").open(encoding="utf-8")))
    assert any(x["slug"] == "ledger-export-test" for x in rows)
    assert r.json()["rows"] >= 1
