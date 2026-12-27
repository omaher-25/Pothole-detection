"""End-to-end pipeline test with synthetic road frames and heuristic detector."""

from pathlib import Path

import numpy as np

from pothole_detector.config import AppConfig, DetectorConfig, GPSConfig, ReportConfig, StreamConfig, TrackerConfig, WebConfig
from pothole_detector.pipeline import PotholePipeline
from pothole_detector.stream import BaseStreamReader


class _FakeRoadStream(BaseStreamReader):
    def __init__(self, frames: list[np.ndarray]) -> None:
        self._frames = frames
        self._idx = 0

    def start(self) -> None:
        return None

    def read(self, timeout_sec: float = 2.0) -> tuple[bool, np.ndarray | None]:
        del timeout_sec
        if self._idx >= len(self._frames):
            return False, None
        frame = self._frames[self._idx]
        self._idx += 1
        return True, frame

    def stop(self) -> None:
        return None


def _make_pothole_frame() -> np.ndarray:
    frame = np.full((240, 320, 3), 130, dtype=np.uint8)
    # Dark pothole depression in lower road ROI
    frame[130:190, 100:180] = 25
    return frame


def test_end_to_end_pipeline_logs_and_exports(tmp_path: Path) -> None:
    frames = [_make_pothole_frame() for _ in range(4)]
    cfg = AppConfig(
        stream=StreamConfig(source="fake"),
        detector=DetectorConfig(backend="heuristic", conf_threshold=0.35),
        gps=GPSConfig(mode="static", static_lat=28.6139, static_lon=77.2090),
        tracker=TrackerConfig(dedup_radius_meters=10.0, min_confirm_frames=2),
        report=ReportConfig(output_dir=tmp_path),
        web=WebConfig(enabled=True, host="127.0.0.1", port=0),
    )

    pipeline = PotholePipeline(cfg, stream_reader=_FakeRoadStream(frames))
    generated = pipeline.run(show_preview=False, max_frames=4)

    assert generated.html_path.exists()
    assert generated.csv_path.exists()
    assert generated.geojson_path.exists()
    csv_lines = generated.csv_path.read_text(encoding="utf-8").strip().splitlines()
    # Header + 1 deduplicated pothole despite 4 consecutive frames
    assert len(csv_lines) == 2
