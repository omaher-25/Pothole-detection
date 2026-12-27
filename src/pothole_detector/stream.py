"""Low-latency video stream readers for ESP32-CAM Wi-Fi MJPEG and local sources."""

from __future__ import annotations

import logging
import threading
import time
from abc import ABC, abstractmethod

import numpy as np
import requests

from pothole_detector.config import StreamConfig

logger = logging.getLogger(__name__)

_JPEG_SOI = b"\xff\xd8"
_JPEG_EOI = b"\xff\xd9"


class BaseStreamReader(ABC):
    """Context-managed video frame reader yielding BGR NumPy arrays."""

    @abstractmethod
    def start(self) -> None:
        """Open stream and begin background acquisition."""

    @abstractmethod
    def read(self, timeout_sec: float = 2.0) -> tuple[bool, np.ndarray | None]:
        """Return (ok, frame_bgr). Non-stale latest frame when available."""

    @abstractmethod
    def stop(self) -> None:
        """Release stream resources cleanly."""

    def __enter__(self) -> BaseStreamReader:
        self.start()
        return self

    def __exit__(self, *_: object) -> None:
        self.stop()


class MJPEGStreamReader(BaseStreamReader):
    """Low-latency threaded MJPEG HTTP reader tailored for ESP32-CAM over Wi-Fi.

    Parses JPEG SOI/EOI markers directly from the HTTP byte stream and keeps only
    the freshest decoded frame so slow inference never causes multi-second lag.
    """

    def __init__(self, cfg: StreamConfig) -> None:
        self.cfg = cfg
        self._stop_event = threading.Event()
        self._frame_event = threading.Event()
        self._lock = threading.Lock()
        self._latest_frame: np.ndarray | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._worker, daemon=True, name="esp32-mjpeg")
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=3.0)
            self._thread = None

    def read(self, timeout_sec: float = 2.0) -> tuple[bool, np.ndarray | None]:
        if not self._frame_event.wait(timeout=timeout_sec):
            return False, None
        with self._lock:
            if self._latest_frame is None:
                return False, None
            frame = self._latest_frame.copy()
            self._frame_event.clear()
            return True, frame

    def _decode_jpeg(self, jpeg_bytes: bytes) -> np.ndarray | None:
        try:
            import cv2  # type: ignore
        except ImportError as exc:
            raise ImportError(
                "opencv-python is required to decode MJPEG frames. Install with: pip install opencv-python"
            ) from exc

        arr = np.frombuffer(jpeg_bytes, dtype=np.uint8)
        frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        return frame

    def _worker(self) -> None:
        attempts = 0
        while not self._stop_event.is_set():
            try:
                logger.info("Connecting to ESP32-CAM stream at %s", self.cfg.source)
                with requests.get(
                    self.cfg.source,
                    stream=True,
                    timeout=(self.cfg.connect_timeout_sec, self.cfg.read_timeout_sec),
                ) as resp:
                    resp.raise_for_status()
                    attempts = 0
                    buf = bytearray()
                    for chunk in resp.iter_content(chunk_size=8192):
                        if self._stop_event.is_set():
                            return
                        if not chunk:
                            continue
                        buf.extend(chunk)
                        # Extract all complete JPEGs in buffer and keep only the newest
                        latest_jpeg: bytes | None = None
                        while True:
                            start = buf.find(_JPEG_SOI)
                            if start == -1:
                                buf.clear()
                                break
                            end = buf.find(_JPEG_EOI, start + 2)
                            if end == -1:
                                if start > 0:
                                    del buf[:start]
                                break
                            latest_jpeg = bytes(buf[start : end + 2])
                            del buf[: end + 2]

                        if latest_jpeg is not None:
                            frame = self._decode_jpeg(latest_jpeg)
                            if frame is not None:
                                with self._lock:
                                    self._latest_frame = frame
                                    self._frame_event.set()
            except Exception as exc:
                attempts += 1
                logger.warning("MJPEG stream error (%s); reconnect attempt %d", exc, attempts)
                if self.cfg.max_reconnects > 0 and attempts >= self.cfg.max_reconnects:
                    logger.error("Reached max reconnect attempts (%d); stopping stream.", self.cfg.max_reconnects)
                    return
                self._stop_event.wait(self.cfg.reconnect_delay_sec)


class OpenCVStreamReader(BaseStreamReader):
    """Stream reader for local webcams (e.g. '0') or recorded road video files."""

    def __init__(self, cfg: StreamConfig) -> None:
        self.cfg = cfg
        self._cap = None

    def start(self) -> None:
        try:
            import cv2  # type: ignore
        except ImportError as exc:
            raise ImportError(
                "opencv-python is required for local camera/video reading. Install with: pip install opencv-python"
            ) from exc

        src: int | str = int(self.cfg.source) if self.cfg.source.isdigit() else self.cfg.source
        self._cap = cv2.VideoCapture(src)
        if not self._cap.isOpened():
            raise RuntimeError(f"Failed to open video source: {self.cfg.source}")

    def read(self, timeout_sec: float = 2.0) -> tuple[bool, np.ndarray | None]:
        del timeout_sec
        if self._cap is None:
            return False, None
        ok, frame = self._cap.read()
        if not ok:
            return False, None
        return True, frame

    def stop(self) -> None:
        if self._cap is not None:
            self._cap.release()
            self._cap = None


def create_stream_reader(cfg: StreamConfig) -> BaseStreamReader:
    """Create the right stream reader for an ESP32-CAM URL, webcam, or video file."""
    src_lower = cfg.source.strip().lower()
    if src_lower.startswith("http://") or src_lower.startswith("https://"):
        return MJPEGStreamReader(cfg)
    return OpenCVStreamReader(cfg)
