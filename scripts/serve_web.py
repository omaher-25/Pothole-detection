#!/usr/bin/env python3
"""Serve saved pothole detections, map, snapshots, and exports on a local website."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pothole_detector.config import ReportConfig, WebConfig
from pothole_detector.reporter import ReportGenerator
from pothole_detector.storage import PotholeStore
from pothole_detector.web import LocalWebDashboard


def main() -> None:
    parser = argparse.ArgumentParser(description="Browse stored pothole detections on a local website.")
    parser.add_argument("--output-dir", default="reports", help="Directory containing potholes.db and snapshots/.")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (use 0.0.0.0 to view from other devices on LAN).")
    parser.add_argument("--port", type=int, default=8080, help="Local web server port.")
    args = parser.parse_args()

    report_cfg = ReportConfig(output_dir=Path(args.output_dir))
    web_cfg = WebConfig(enabled=True, host=args.host, port=args.port)
    store = PotholeStore(report_cfg)
    reporter = ReportGenerator(report_cfg)

    dashboard = LocalWebDashboard(web_cfg, store, reporter, backend_name="archive")
    try:
        with dashboard:
            print(f"Local Pothole Dashboard running at: {dashboard.url}")
            print("Press Ctrl+C to stop.")
            while True:
                time.sleep(1.0)
    except KeyboardInterrupt:
        print("\nStopping local dashboard...")
    finally:
        store.close()


if __name__ == "__main__":
    main()
