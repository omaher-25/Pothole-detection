"""Real-time pipeline orchestrating ESP32-CAM stream, model inference, GPS, and reporting."""

from __future__ import annotations

import logging
import time

from pothole_detector.config import AppConfig
from pothole_detector.gps import LocationProvider
from pothole_detector.model.detector import BaseDetector, create_detector
from pothole_detector.reporter import GeneratedReports, ReportGenerator
from pothole_detector.storage import PotholeStore, draw_detections
from pothole_detector.stream import BaseStreamReader, create_stream_reader
from pothole_detector.tracker import PotholeDeduplicator
from pothole_detector.web import LocalWebDashboard

logger = logging.getLogger(__name__)


class PotholePipeline:
    """Connects stream acquisition, lightweight detection, GPS tagging, and auto-reporting."""

    def __init__(
        self,
        cfg: AppConfig,
        detector: BaseDetector | None = None,
        stream_reader: BaseStreamReader | None = None,
        location_provider: LocationProvider | None = None,
    ) -> None:
        self.cfg = cfg
        self.detector = detector or create_detector(cfg.detector)
        self.stream = stream_reader or create_stream_reader(cfg.stream)
        self.gps = location_provider or LocationProvider(cfg.gps)
        self.dedup = PotholeDeduplicator(cfg.tracker)
        self.store = PotholeStore(cfg.report)
        self.reporter = ReportGenerator(cfg.report)
        self.web: LocalWebDashboard | None = (
            LocalWebDashboard(cfg.web, self.store, self.reporter, backend_name=cfg.detector.backend)
            if cfg.web.enabled
            else None
        )

    def run(self, show_preview: bool = False, max_frames: int = 0) -> GeneratedReports:
        """Run the detection loop until stopped or max_frames reached, then export reports."""
        frame_count = 0
        last_export_ts = time.time()
        fps_ema = 0.0
        prev_ts = time.perf_counter()

        try:
            with self.gps, self.stream:
                if self.web is not None:
                    if self.cfg.gps.mode == "serial":
                        print(
                            f"NEO-6M Serial GPS listening on port={self.cfg.gps.serial_port} "
                            f"({self.cfg.gps.serial_baud} baud). Place antenna outdoors/near window for satellite fix."
                        )
                    elif self.cfg.gps.mode == "esp32":
                        print(
                            f"Polling NEO-6M GPS from ESP32-CAM at: {self.cfg.gps.esp32_gps_url} "
                            "(place GPS antenna outdoors/near window for satellite fix)."
                        )
                    self.web.start()
                    print(f"Local Web Dashboard running at: {self.web.url}")

                while max_frames <= 0 or frame_count < max_frames:
                    if self.web is not None and self.web.pipeline_stop_requested:
                        logger.info("Stop requested from local web dashboard; saving report...")
                        break
                    ok, frame = self.stream.read(timeout_sec=2.0)
                    if not ok or frame is None:
                        continue

                    frame_count += 1
                    if self.cfg.stream.frame_skip > 1 and (frame_count % self.cfg.stream.frame_skip != 0):
                        continue

                    detections = self.detector.detect(frame)
                    fix = self.gps.get_fix()

                    now_perf = time.perf_counter()
                    dt = max(1e-4, now_perf - prev_ts)
                    prev_ts = now_perf
                    inst_fps = 1.0 / dt
                    fps_ema = inst_fps if fps_ema == 0.0 else (0.85 * fps_ema + 0.15 * inst_fps)

                    if self.web is not None:
                        self.web.update_live_frame(frame, detections, fix, fps=fps_ema, frames_processed=frame_count)

                    action, best_det, existing_id = self.dedup.process_frame_detections(detections, fix)

                    if action == "insert" and best_det is not None:
                        stem = f"pothole_{int(time.time() * 1000)}"
                        snap_rel = self.store.save_snapshot(frame, detections, stem)
                        new_id = self.store.insert_pothole(
                            latitude=fix.lat,
                            longitude=fix.lon,
                            detection=best_det,
                            gps_source=fix.source,
                            snapshot_rel_path=snap_rel,
                        )
                        self.dedup.register_inserted(new_id, fix, best_det.confidence)
                        self.reporter.generate(self.store.list_potholes())
                        last_export_ts = time.time()
                        logger.info(
                            "Logged pothole #%d (%s, %.0f%%) at %.6f, %.6f",
                            new_id,
                            best_det.severity,
                            best_det.confidence * 100,
                            fix.lat,
                            fix.lon,
                        )
                    elif action == "upgrade" and best_det is not None and existing_id is not None:
                        stem = f"pothole_{existing_id}_best"
                        snap_rel = self.store.save_snapshot(frame, detections, stem)
                        self.store.update_pothole(existing_id, best_det, snap_rel)
                        self.reporter.generate(self.store.list_potholes())
                        last_export_ts = time.time()

                    if time.time() - last_export_ts >= self.cfg.report.auto_export_interval_sec:
                        self.reporter.generate(self.store.list_potholes())
                        last_export_ts = time.time()

                    if show_preview:
                        if not self._show_cv_window(frame, detections, fix.lat, fix.lon):
                            break
        except KeyboardInterrupt:
            logger.info("Interrupted by user; finalizing reports...")
        finally:
            if self.web is not None:
                self.web.stop()
            records = self.store.list_potholes()
            generated = self.reporter.generate(records)
            self.store.close()
            if show_preview:
                self._close_cv_window()
        return generated

    @staticmethod
    def _show_cv_window(frame: object, detections: list, lat: float, lon: float) -> bool:
        try:
            import cv2  # type: ignore
        except ImportError:
            return True
        vis = draw_detections(frame, detections)  # type: ignore[arg-type]
        cv2.putText(
            vis,
            f"GPS: {lat:.5f}, {lon:.5f} | Detections: {len(detections)} | Press 'q' to quit",
            (10, 24),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (255, 255, 255),
            2,
            cv2.LINE_AA,
        )
        cv2.imshow("ESP32-CAM Pothole Detector", vis)
        return (cv2.waitKey(1) & 0xFF) != ord("q")

    @staticmethod
    def _close_cv_window() -> None:
        try:
            import cv2  # type: ignore

            cv2.destroyAllWindows()
        except ImportError:
            pass
