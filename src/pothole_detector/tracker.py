"""Spatial and temporal pothole deduplication to prevent duplicate reports."""

from __future__ import annotations

import math
import time
from dataclasses import dataclass

from pothole_detector.config import TrackerConfig
from pothole_detector.gps import GPSFix
from pothole_detector.model.detector import Detection

_EARTH_RADIUS_M = 6_371_000.0


def haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Compute great-circle distance in meters between two WGS84 points."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlam = math.radians(lon2 - lon1)

    a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlam / 2.0) ** 2
    return 2.0 * _EARTH_RADIUS_M * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))


@dataclass(slots=True)
class TrackedPothole:
    """Previously logged pothole kept in memory for deduplication."""

    record_id: int
    lat: float
    lon: float
    last_seen_ts: float
    best_confidence: float


class PotholeDeduplicator:
    """Filters transient false positives and merges repeated detections of the same pothole."""

    def __init__(self, cfg: TrackerConfig) -> None:
        self.cfg = cfg
        self._recent: list[TrackedPothole] = []
        self._consecutive_hits = 0

    def process_frame_detections(
        self,
        detections: list[Detection],
        fix: GPSFix,
        now_ts: float | None = None,
    ) -> tuple[str, Detection | None, int | None]:
        """Decide whether current frame detections represent a new or stronger pothole.

        Returns:
            ("ignore", None, None): No confirmed pothole or duplicate without improvement.
            ("insert", best_det, None): New distinct pothole confirmed; insert into DB.
            ("upgrade", best_det, record_id): Same pothole seen with higher confidence; update snapshot/conf.
        """
        now = time.time() if now_ts is None else now_ts

        if not detections:
            self._consecutive_hits = 0
            return "ignore", None, None

        self._consecutive_hits += 1
        if self._consecutive_hits < self.cfg.min_confirm_frames:
            return "ignore", None, None

        best = max(detections, key=lambda d: (d.confidence, d.area_ratio))

        # Prune expired entries outside cooldown window only if far away; keep nearby active
        for entry in self._recent:
            dist = haversine_meters(fix.lat, fix.lon, entry.lat, entry.lon)
            age = now - entry.last_seen_ts
            if dist <= self.cfg.dedup_radius_meters and age <= self.cfg.dedup_cooldown_sec:
                entry.last_seen_ts = now
                if best.confidence > entry.best_confidence + 0.05:
                    entry.best_confidence = best.confidence
                    return "upgrade", best, entry.record_id
                return "ignore", None, None

        return "insert", best, None

    def register_inserted(self, record_id: int, fix: GPSFix, confidence: float, now_ts: float | None = None) -> None:
        """Record a newly persisted pothole ID so subsequent frames deduplicate against it."""
        now = time.time() if now_ts is None else now_ts
        self._recent.append(
            TrackedPothole(
                record_id=record_id,
                lat=fix.lat,
                lon=fix.lon,
                last_seen_ts=now,
                best_confidence=confidence,
            )
        )
        # Keep memory bounded on long drives
        if len(self._recent) > 500:
            self._recent = self._recent[-250:]
