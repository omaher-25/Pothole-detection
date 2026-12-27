"""Configuration dataclasses for the pothole detection pipeline."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal


@dataclass(slots=True)
class StreamConfig:
    """Video stream acquisition settings (ESP32-CAM MJPEG, webcam, or video file)."""

    source: str = "http://192.168.4.1:81/stream"
    connect_timeout_sec: float = 5.0
    read_timeout_sec: float = 5.0
    reconnect_delay_sec: float = 1.5
    max_reconnects: int = 0  # 0 = unlimited reconnect attempts
    frame_skip: int = 1  # Process every Nth frame to keep CPU usage low


@dataclass(slots=True)
class DetectorConfig:
    """Lightweight model inference settings."""

    backend: Literal["onnx_yolo", "heuristic"] = "onnx_yolo"
    model_path: Path = Path("models/pothole_yolov8n.onnx")
    input_size: int = 416  # 320 or 416 is ideal for low-latency CPU inference
    conf_threshold: float = 0.35
    iou_threshold: float = 0.45
    min_box_area_ratio: float = 0.002  # Ignore tiny noise boxes < 0.2% of frame
    max_box_area_ratio: float = 0.65  # Ignore full-frame false positives
    num_threads: int = 4


@dataclass(slots=True)
class GPSConfig:
    """Location provider settings for geotagging detections."""

    mode: Literal["esp32", "serial", "simulated", "static"] = "esp32"
    serial_port: str = "auto"
    serial_baud: int = 9600
    esp32_gps_url: str = "http://192.168.4.1/gps"
    esp32_poll_interval_sec: float = 1.0
    static_lat: float = 28.6139
    static_lon: float = 77.2090
    route_file: Path | None = None
    max_fix_age_sec: float = 15.0


@dataclass(slots=True)
class TrackerConfig:
    """Spatial and temporal deduplication settings."""

    dedup_radius_meters: float = 8.0
    dedup_cooldown_sec: float = 12.0
    min_confirm_frames: int = 2  # Require detection in >=2 frames to reject flicker


@dataclass(slots=True)
class ReportConfig:
    """Storage and automated report output settings."""

    output_dir: Path = Path("reports")
    db_name: str = "potholes.db"
    snapshots_subdir: str = "snapshots"
    report_title: str = "Automated Road Pothole Inspection Report"
    save_annotated_snapshots: bool = True
    auto_export_interval_sec: float = 30.0


@dataclass(slots=True)
class WebConfig:
    """Local live web dashboard server settings."""

    enabled: bool = True
    host: str = "127.0.0.1"
    port: int = 8080


@dataclass(slots=True)
class AppConfig:
    """Top-level configuration aggregating all subsystem configs."""

    stream: StreamConfig = field(default_factory=StreamConfig)
    detector: DetectorConfig = field(default_factory=DetectorConfig)
    gps: GPSConfig = field(default_factory=GPSConfig)
    tracker: TrackerConfig = field(default_factory=TrackerConfig)
    report: ReportConfig = field(default_factory=ReportConfig)
    web: WebConfig = field(default_factory=WebConfig)
