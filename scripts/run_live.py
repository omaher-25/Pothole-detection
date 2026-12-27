#!/usr/bin/env python3
"""Run live pothole detection on ESP32-CAM stream, webcam, or recorded road video."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pothole_detector.config import AppConfig, DetectorConfig, GPSConfig, ReportConfig, StreamConfig, TrackerConfig, WebConfig
from pothole_detector.gps import derive_esp32_gps_url
from pothole_detector.pipeline import PotholePipeline


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="ESP32-CAM Pothole Detection & Auto Report Generator")
    parser.add_argument(
        "--source",
        default="http://192.168.4.1:81/stream",
        help="ESP32-CAM stream URL, webcam index (e.g. 0), or road video path.",
    )
    parser.add_argument(
        "--backend",
        choices=["onnx_yolo", "heuristic"],
        default="onnx_yolo",
        help="Detector backend. Use 'heuristic' to test pipeline without an ONNX model.",
    )
    parser.add_argument(
        "--model",
        default="models/pothole_yolov8n.onnx",
        help="Path to exported ONNX model file.",
    )
    parser.add_argument("--input-size", type=int, default=416, help="Model input resolution (320 or 416).")
    parser.add_argument("--conf", type=float, default=0.35, help="Detection confidence threshold.")
    parser.add_argument(
        "--gps-mode",
        choices=["esp32", "serial", "simulated", "static"],
        default="esp32",
        help="GPS source mode ('esp32' reads NEO-6M wired to ESP32-CAM, 'serial' reads USB NEO-6M).",
    )
    parser.add_argument("--serial-port", default="auto", help="Serial device for NEO-6M GPS ('auto' or e.g. /dev/ttyUSB0).")
    parser.add_argument(
        "--esp32-gps-url",
        default="auto",
        help="ESP32-CAM /gps JSON URL ('auto' derives http://<esp32-ip>/gps from --source).",
    )
    parser.add_argument("--lat", type=float, default=28.6139, help="Fallback/static latitude.")
    parser.add_argument("--lon", type=float, default=77.2090, help="Fallback/static longitude.")
    parser.add_argument("--output-dir", default="reports", help="Directory for DB, snapshots, and HTML/CSV/GeoJSON.")
    parser.add_argument("--dedup-radius", type=float, default=8.0, help="Deduplication radius in meters.")
    parser.add_argument("--web-host", default="127.0.0.1", help="Host for local live web dashboard.")
    parser.add_argument("--web-port", type=int, default=8080, help="Port for local live web dashboard.")
    parser.add_argument("--no-web", action="store_true", help="Disable the local live web dashboard.")
    parser.add_argument("--show", action="store_true", help="Display live annotated video window.")
    parser.add_argument("--max-frames", type=int, default=0, help="Stop after N frames (0 = run until Ctrl+C / 'q').")
    return parser.parse_args()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    args = parse_args()

    esp32_gps_url = derive_esp32_gps_url(args.source) if args.esp32_gps_url == "auto" else args.esp32_gps_url

    cfg = AppConfig(
        stream=StreamConfig(source=args.source),
        detector=DetectorConfig(
            backend=args.backend,
            model_path=Path(args.model),
            input_size=args.input_size,
            conf_threshold=args.conf,
        ),
        gps=GPSConfig(
            mode=args.gps_mode,
            serial_port=args.serial_port,
            esp32_gps_url=esp32_gps_url,
            static_lat=args.lat,
            static_lon=args.lon,
        ),
        tracker=TrackerConfig(dedup_radius_meters=args.dedup_radius),
        report=ReportConfig(output_dir=Path(args.output_dir)),
        web=WebConfig(enabled=not args.no_web, host=args.web_host, port=args.web_port),
    )

    pipeline = PotholePipeline(cfg)
    generated = pipeline.run(show_preview=args.show, max_frames=args.max_frames)
    print("\nReports generated successfully:")
    print(f"  Interactive Map & HTML Report : {generated.html_path}")
    print(f"  CSV Spreadsheet               : {generated.csv_path}")
    print(f"  GeoJSON Map Layer             : {generated.geojson_path}")


if __name__ == "__main__":
    main()
