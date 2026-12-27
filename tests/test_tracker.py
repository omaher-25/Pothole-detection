"""Tests for GPS coordinate deduplication and confirmation frame filtering."""

from pothole_detector.config import TrackerConfig
from pothole_detector.gps import GPSFix
from pothole_detector.model.detector import Detection
from pothole_detector.tracker import PotholeDeduplicator, haversine_meters


def _det(conf: float = 0.7) -> Detection:
    return Detection(x1=100, y1=180, x2=220, y2=260, confidence=conf, area_ratio=0.05, severity="HIGH")


def test_haversine_distance_accuracy() -> None:
    d = haversine_meters(28.6139, 77.2090, 28.61399, 77.2090)
    assert 9.0 < d < 11.0


def test_deduplicator_confirms_and_suppresses_nearby_duplicates() -> None:
    dedup = PotholeDeduplicator(TrackerConfig(dedup_radius_meters=8.0, dedup_cooldown_sec=15.0, min_confirm_frames=2))
    fix1 = GPSFix(lat=28.613900, lon=77.209000, timestamp=100.0, source="http")

    # Frame 1: single-frame flicker not yet confirmed
    act, _, _ = dedup.process_frame_detections([_det(0.70)], fix1, now_ts=100.0)
    assert act == "ignore"

    # Frame 2: confirmed -> insert
    act, det, _ = dedup.process_frame_detections([_det(0.72)], fix1, now_ts=100.2)
    assert act == "insert"
    assert det is not None
    dedup.register_inserted(1, fix1, det.confidence, now_ts=100.2)

    # Frame 3: ~2 meters away with same confidence -> suppressed
    fix_near = GPSFix(lat=28.613915, lon=77.209005, timestamp=101.0, source="http")
    act, _, _ = dedup.process_frame_detections([_det(0.73)], fix_near, now_ts=101.0)
    assert act == "ignore"

    # Frame 4: nearby but much stronger confidence -> upgrade snapshot
    act, det_up, rec_id = dedup.process_frame_detections([_det(0.91)], fix_near, now_ts=102.0)
    assert act == "upgrade"
    assert rec_id == 1
    assert det_up is not None and det_up.confidence == 0.91

    # Frame 5: 30 meters down the road -> new pothole insert
    fix_far = GPSFix(lat=28.614200, lon=77.209000, timestamp=105.0, source="http")
    act, _, _ = dedup.process_frame_detections([_det(0.80)], fix_far, now_ts=105.0)
    assert act == "insert"
