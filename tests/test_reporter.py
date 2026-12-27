"""Tests for SQLite storage and HTML/CSV/GeoJSON report generation."""

import csv
import json
from pathlib import Path

import numpy as np

from pothole_detector.config import ReportConfig
from pothole_detector.model.detector import Detection
from pothole_detector.reporter import ReportGenerator, build_google_maps_route_url
from pothole_detector.storage import PotholeStore


def test_storage_and_report_generation(tmp_path: Path) -> None:
    cfg = ReportConfig(output_dir=tmp_path)
    store = PotholeStore(cfg)

    frame = np.full((120, 160, 3), 110, dtype=np.uint8)
    d1 = Detection(x1=20, y1=40, x2=80, y2=95, confidence=0.88, area_ratio=0.17, severity="HIGH")
    d2 = Detection(x1=30, y1=50, x2=60, y2=75, confidence=0.62, area_ratio=0.03, severity="LOW")

    snap1 = store.save_snapshot(frame, [d1], "p1")
    snap2 = store.save_snapshot(frame, [d2], "p2")
    store.insert_pothole(28.6139, 77.2090, d1, "http", snap1, detected_at="2026-12-12T10:00:00+05:30")
    store.insert_pothole(28.6150, 77.2105, d2, "http", snap2, detected_at="2026-12-12T10:01:00+05:30")

    records = store.list_potholes()
    assert len(records) == 2
    assert records[0].google_maps_url == "https://www.google.com/maps?q=28.613900,77.209000"

    reports = ReportGenerator(cfg).generate(records)
    store.close()

    assert reports.html_path.exists()
    html_text = reports.html_path.read_text(encoding="utf-8")
    assert "leaflet" in html_text.lower()
    assert "https://www.google.com/maps?q=28.613900,77.209000" in html_text
    assert "https://www.google.com/maps/dir/28.613900,77.209000/28.615000,77.210500" in html_text

    with reports.csv_path.open("r", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 2
    assert rows[0]["severity"] == "HIGH"

    geojson = json.loads(reports.geojson_path.read_text(encoding="utf-8"))
    assert geojson["type"] == "FeatureCollection"
    assert len(geojson["features"]) == 2
    assert geojson["features"][0]["geometry"]["coordinates"] == [77.2090, 28.6139]

    assert build_google_maps_route_url(records) == (
        "https://www.google.com/maps/dir/28.613900,77.209000/28.615000,77.210500"
    )
