"""SQLite persistence and annotated evidence snapshot storage."""

from __future__ import annotations

import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from pothole_detector.config import ReportConfig
from pothole_detector.model.detector import Detection


def build_google_maps_pin_url(lat: float, lon: float) -> str:
    """Return a free, API-keyless Google Maps pin link for a coordinate."""
    return f"https://www.google.com/maps?q={lat:.6f},{lon:.6f}"


@dataclass(slots=True)
class PotholeRecord:
    """Persisted pothole detection entry."""

    id: int
    detected_at: str
    latitude: float
    longitude: float
    severity: str
    confidence: float
    area_ratio: float
    gps_source: str
    snapshot_path: str
    google_maps_url: str


def draw_detections(frame_bgr: np.ndarray, detections: list[Detection]) -> np.ndarray:
    """Draw bounding boxes and severity labels onto a copy of the frame."""
    annotated = frame_bgr.copy()
    try:
        import cv2  # type: ignore
    except ImportError:
        return annotated

    colors = {
        "HIGH": (48, 48, 239),     # Red in BGR
        "MEDIUM": (11, 158, 245),  # Amber in BGR
        "LOW": (94, 197, 34),      # Green in BGR
    }
    for det in detections:
        color = colors.get(det.severity, (0, 255, 255))
        cv2.rectangle(annotated, (det.x1, det.y1), (det.x2, det.y2), color, 2)
        text = f"{det.severity} {det.confidence:.0%}"
        cv2.rectangle(annotated, (det.x1, max(0, det.y1 - 22)), (det.x1 + 145, det.y1), color, -1)
        cv2.putText(
            annotated,
            text,
            (det.x1 + 4, max(15, det.y1 - 6)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.5,
            (255, 255, 255),
            1,
            cv2.LINE_AA,
        )
    return annotated


class PotholeStore:
    """SQLite database and snapshot manager for detected potholes."""

    def __init__(self, cfg: ReportConfig) -> None:
        self.cfg = cfg
        self.output_dir = Path(cfg.output_dir)
        self.snapshots_dir = self.output_dir / cfg.snapshots_subdir
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.snapshots_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.output_dir / cfg.db_name
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS potholes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    detected_at TEXT NOT NULL,
                    latitude REAL NOT NULL,
                    longitude REAL NOT NULL,
                    severity TEXT NOT NULL,
                    confidence REAL NOT NULL,
                    area_ratio REAL NOT NULL,
                    gps_source TEXT NOT NULL,
                    snapshot_path TEXT NOT NULL
                )
                """
            )
            self._conn.commit()

    def save_snapshot(
        self,
        frame_bgr: np.ndarray,
        detections: list[Detection],
        stem: str,
    ) -> str:
        """Save evidence image and return path relative to output_dir."""
        to_save = draw_detections(frame_bgr, detections) if self.cfg.save_annotated_snapshots else frame_bgr
        try:
            import cv2  # type: ignore

            rel_path = f"{self.cfg.snapshots_subdir}/{stem}.jpg"
            abs_path = self.output_dir / rel_path
            cv2.imwrite(str(abs_path), to_save, [cv2.IMWRITE_JPEG_QUALITY, 88])
            return rel_path
        except ImportError:
            # Save uncompressed PPM so snapshot persistence still works without OpenCV
            rel_path = f"{self.cfg.snapshots_subdir}/{stem}.ppm"
            abs_path = self.output_dir / rel_path
            rgb = to_save[:, :, ::-1]
            h, w = rgb.shape[:2]
            header = f"P6\n{w} {h}\n255\n".encode("ascii")
            abs_path.write_bytes(header + rgb.astype(np.uint8).tobytes())
            return rel_path

    def insert_pothole(
        self,
        latitude: float,
        longitude: float,
        detection: Detection,
        gps_source: str,
        snapshot_rel_path: str,
        detected_at: str | None = None,
    ) -> int:
        ts = detected_at or datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO potholes (
                    detected_at, latitude, longitude, severity, confidence, area_ratio, gps_source, snapshot_path
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ts,
                    float(latitude),
                    float(longitude),
                    detection.severity,
                    float(detection.confidence),
                    float(detection.area_ratio),
                    gps_source,
                    snapshot_rel_path,
                ),
            )
            self._conn.commit()
            assert cur.lastrowid is not None
            return int(cur.lastrowid)

    def update_pothole(
        self,
        record_id: int,
        detection: Detection,
        snapshot_rel_path: str,
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                UPDATE potholes
                SET severity = ?, confidence = ?, area_ratio = ?, snapshot_path = ?
                WHERE id = ?
                """,
                (
                    detection.severity,
                    float(detection.confidence),
                    float(detection.area_ratio),
                    snapshot_rel_path,
                    record_id,
                ),
            )
            self._conn.commit()

    def list_potholes(self) -> list[PotholeRecord]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, detected_at, latitude, longitude, severity, confidence, area_ratio, gps_source, snapshot_path
                FROM potholes
                ORDER BY id ASC
                """
            ).fetchall()
        return [
            PotholeRecord(
                id=int(r[0]),
                detected_at=str(r[1]),
                latitude=float(r[2]),
                longitude=float(r[3]),
                severity=str(r[4]),
                confidence=float(r[5]),
                area_ratio=float(r[6]),
                gps_source=str(r[7]),
                snapshot_path=str(r[8]),
                google_maps_url=build_google_maps_pin_url(float(r[2]), float(r[3])),
            )
            for r in rows
        ]

    def close(self) -> None:
        with self._lock:
            self._conn.close()
