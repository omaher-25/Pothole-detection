"""Tests for the local live web dashboard server."""

from pathlib import Path

import numpy as np
import requests

from pothole_detector.config import ReportConfig, WebConfig
from pothole_detector.gps import GPSFix
from pothole_detector.model.detector import Detection
from pothole_detector.reporter import ReportGenerator
from pothole_detector.storage import PotholeStore
from pothole_detector.web import LocalWebDashboard


def test_local_web_dashboard_serves_html_api_snapshots_and_downloads(tmp_path: Path) -> None:
    report_cfg = ReportConfig(output_dir=tmp_path, report_title="Test Pothole Web")
    web_cfg = WebConfig(enabled=True, host="127.0.0.1", port=0)

    store = PotholeStore(report_cfg)
    reporter = ReportGenerator(report_cfg)

    frame = np.full((120, 160, 3), 100, dtype=np.uint8)
    det = Detection(x1=20, y1=30, x2=80, y2=90, confidence=0.91, area_ratio=0.18, severity="HIGH")
    snap_rel = store.save_snapshot(frame, [det], "web_test_1")
    store.insert_pothole(28.6139, 77.2090, det, "http", snap_rel, detected_at="2026-12-12T12:00:00+05:30")

    dashboard = LocalWebDashboard(web_cfg, store, reporter, backend_name="heuristic")
    try:
        with dashboard:
            base = dashboard.url
            dashboard.update_live_frame(
                frame,
                [det],
                GPSFix(lat=28.6140, lon=77.2091, timestamp=100.0, source="http"),
                fps=18.5,
                frames_processed=42,
            )

            home = requests.get(f"{base}/", timeout=3.0)
            assert home.status_code == 200
            assert "Test Pothole Web" in home.text
            assert "/api/data" in home.text
            assert "drawOfflineMap" in home.text
            assert "/frame.jpg" in home.text

            api = requests.get(f"{base}/api/data", timeout=3.0).json()
            assert api["live"] is True
            assert api["telemetry"]["frames"] == 42
            assert api["telemetry"]["backend"] == "heuristic"
            assert api["summary"]["total"] == 1
            assert api["summary"]["high"] == 1
            assert len(api["potholes"]) == 1
            assert api["potholes"][0]["google_maps_url"] == "https://www.google.com/maps?q=28.613900,77.209000"

            snap_resp = requests.get(f"{base}/{snap_rel}", timeout=3.0)
            assert snap_resp.status_code == 200
            assert len(snap_resp.content) > 0

            traversal = requests.get(f"{base}/snapshots/../potholes.db", timeout=3.0)
            assert traversal.status_code == 404

            csv_resp = requests.get(f"{base}/download/csv", timeout=3.0)
            assert csv_resp.status_code == 200
            assert "attachment" in csv_resp.headers.get("Content-Disposition", "")
            assert "28.613900" in csv_resp.text

            geo_resp = requests.get(f"{base}/download/geojson", timeout=3.0)
            assert geo_resp.status_code == 200
            assert geo_resp.json()["type"] == "FeatureCollection"

            assert dashboard.pipeline_stop_requested is False
            stop_resp = requests.post(f"{base}/api/stop", timeout=3.0)
            assert stop_resp.status_code == 200
            assert stop_resp.json()["status"] == "stopping"
            assert dashboard.pipeline_stop_requested is True
            assert (tmp_path / "pothole_report.html").exists()
    finally:
        store.close()
