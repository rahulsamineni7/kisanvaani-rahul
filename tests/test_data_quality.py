"""Tests verifying data quality anomalies are caught and handled cleanly."""

from services.data_service.audit import run_data_quality_audit
from services.data_service.db import DataRepository


def test_data_quality_audit_catches_known_anomalies():
    repo = DataRepository()
    report = run_data_quality_audit(repo.data_pack_dir)
    ids = {f["id"] for f in report["findings"]}
    assert "DQ-001" in ids  # Future delivered_on > 2026-12-01
    assert "DQ-002" in ids  # Delayed orders without delay_reason
    assert "DQ-004" in ids  # Stale Erode groundnut feed
    assert report["total_findings"] >= 7


def test_stale_price_feed_marked_stale():
    repo = DataRepository()
    feed = repo.get_prices_latest_feed()
    erode_gn = [r for r in feed["records"] if r["mandi"] == "Erode" and r["commodity"] == "groundnut"][0]
    assert erode_gn["is_stale"] is True
    assert erode_gn["date"] == "2026-11-24"


def test_orders_future_delivery_flagged():
    repo = DataRepository()
    f6 = repo.get_user_identity("F0006")
    orders = repo.get_farmer_orders(f6, "F0006")
    o12 = [o for o in orders if o["order_id"] == "O00012"][0]
    assert o12["delivery_date_anomaly"] == 1
