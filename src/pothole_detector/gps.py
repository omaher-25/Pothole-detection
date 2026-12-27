"""GPS location providers for geotagging detected potholes."""

from __future__ import annotations

import csv
import logging
import math
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from pothole_detector.config import GPSConfig

logger = logging.getLogger(__name__)


def derive_esp32_gps_url(stream_source: str) -> str:
    """Derive http://<esp32-host>/gps from an ESP32-CAM stream URL."""
    parsed = urlparse(stream_source.strip())
    if parsed.scheme in ("http", "https") and parsed.hostname:
        return f"{parsed.scheme}://{parsed.hostname}/gps"
    return "http://192.168.4.1/gps"


def detect_serial_port() -> str | None:
    """Auto-detect a USB serial adapter (e.g., CP2102/CH340/FT232) for NEO-6M GPS."""
    try:
        from serial.tools import list_ports  # type: ignore
    except ImportError:
        return None

    ports = list(list_ports.comports())
    usb_candidates = [
        p.device
        for p in ports
        if any(tag in p.device.lower() for tag in ("ttyusb", "ttyacm", "usbserial", "usbmodem"))
        or (p.vid is not None)
    ]
    if usb_candidates:
        return usb_candidates[0]
    return ports[0].device if ports else None


@dataclass(slots=True)
class GPSFix:
    """Single geographic coordinate fix."""

    lat: float
    lon: float
    timestamp: float
    source: str
    speed_kmh: float = 0.0


def _nmea_coord_to_decimal(raw_val: str, hemi: str) -> float | None:
    """Convert NMEA ddmm.mmmm / dddmm.mmmm format to signed decimal degrees."""
    if not raw_val or not hemi or "." not in raw_val:
        return None
    dot_idx = raw_val.index(".")
    deg_digits = dot_idx - 2
    if deg_digits <= 0:
        return None
    try:
        degrees = float(raw_val[:deg_digits])
        minutes = float(raw_val[deg_digits:])
    except ValueError:
        return None

    dec = degrees + minutes / 60.0
    if hemi.upper() in ("S", "W"):
        dec = -dec
    return dec


def parse_nmea_sentence(sentence: str) -> tuple[float, float, float] | None:
    """Parse $GPGGA/$GNGGA or $GPRMC/$GNRMC sentence into (lat, lon, speed_kmh).

    Returns None if the sentence is invalid, checksum fails, or GPS has no fix.
    """
    line = sentence.strip()
    if not line.startswith("$"):
        return None

    if "*" in line:
        body, checksum_hex = line[1:].split("*", 1)
        expected = 0
        for ch in body:
            expected ^= ord(ch)
        try:
            if int(checksum_hex[:2], 16) != expected:
                return None
        except ValueError:
            return None
    else:
        body = line[1:]

    parts = body.split(",")
    talker = parts[0].upper()

    if talker.endswith("GGA") and len(parts) >= 7:
        fix_quality = parts[6]
        if not fix_quality or fix_quality == "0":
            return None
        lat = _nmea_coord_to_decimal(parts[2], parts[3])
        lon = _nmea_coord_to_decimal(parts[4], parts[5])
        if lat is None or lon is None:
            return None
        return lat, lon, 0.0

    if talker.endswith("RMC") and len(parts) >= 8:
        status = parts[2].upper()
        if status != "A":  # A = active fix, V = void
            return None
        lat = _nmea_coord_to_decimal(parts[3], parts[4])
        lon = _nmea_coord_to_decimal(parts[5], parts[6])
        if lat is None or lon is None:
            return None
        speed_knots = float(parts[7]) if parts[7] else 0.0
        return lat, lon, speed_knots * 1.852

    return None


class LocationProvider:
    """Unified GPS provider supporting ESP32-CAM NEO-6M polling, USB serial NMEA, static, or simulated routes."""

    def __init__(self, cfg: GPSConfig) -> None:
        self.cfg = cfg
        self._lock = threading.Lock()
        self._latest_fix: GPSFix | None = None
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._sim_start = time.time()
        self._route_points = self._load_route(cfg.route_file) if cfg.route_file else []

    def start(self) -> None:
        """Start background GPS polling according to cfg.mode."""
        if self.cfg.mode == "static":
            self.update_fix(self.cfg.static_lat, self.cfg.static_lon, source="static")
            return

        if self.cfg.mode == "simulated":
            self._sim_start = time.time()
            return

        if self.cfg.mode == "serial":
            self._stop_event.clear()
            self._thread = threading.Thread(target=self._serial_worker, daemon=True, name="gps-serial")
            self._thread.start()
            return

        if self.cfg.mode == "esp32":
            self._stop_event.clear()
            self._thread = threading.Thread(target=self._esp32_worker, daemon=True, name="gps-esp32")
            self._thread.start()
            return

        raise ValueError(f"Unsupported GPS mode: {self.cfg.mode}")

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def update_fix(self, lat: float, lon: float, source: str = "esp32_neo6m", speed_kmh: float = 0.0) -> None:
        with self._lock:
            self._latest_fix = GPSFix(
                lat=float(lat),
                lon=float(lon),
                timestamp=time.time(),
                source=source,
                speed_kmh=float(speed_kmh),
            )

    def get_fix(self) -> GPSFix:
        """Return the current GPSFix (falls back to static coords if live fix expired)."""
        if self.cfg.mode == "simulated":
            return self._simulated_fix()

        with self._lock:
            fix = self._latest_fix

        if fix is not None:
            age = time.time() - fix.timestamp
            if self.cfg.mode == "static" or age <= self.cfg.max_fix_age_sec:
                return fix

        return GPSFix(
            lat=self.cfg.static_lat,
            lon=self.cfg.static_lon,
            timestamp=time.time(),
            source="fallback_static",
        )

    def _simulated_fix(self) -> GPSFix:
        elapsed = time.time() - self._sim_start
        if self._route_points:
            idx = int(elapsed / 2.0) % len(self._route_points)
            lat, lon = self._route_points[idx]
            return GPSFix(lat=lat, lon=lon, timestamp=time.time(), source="simulated_route", speed_kmh=25.0)

        # Gentle ~400m road loop around static_lat/static_lon for indoor demos
        angle = elapsed * 0.08
        dlat = 0.0018 * math.sin(angle)
        dlon = 0.0022 * math.cos(angle)
        return GPSFix(
            lat=self.cfg.static_lat + dlat,
            lon=self.cfg.static_lon + dlon,
            timestamp=time.time(),
            source="simulated",
            speed_kmh=24.0,
        )

    @staticmethod
    def _load_route(path: Path) -> list[tuple[float, float]]:
        if not path.exists():
            return []
        points: list[tuple[float, float]] = []
        with path.open("r", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                if "lat" in row and "lon" in row:
                    points.append((float(row["lat"]), float(row["lon"])))
        return points

    def _serial_worker(self) -> None:
        try:
            import serial  # type: ignore
        except ImportError as exc:
            logger.error("pyserial not installed: %s", exc)
            return

        while not self._stop_event.is_set():
            port = self.cfg.serial_port
            if port.lower() == "auto":
                port = detect_serial_port() or "/dev/ttyUSB0"
            try:
                logger.info("Opening NEO-6M GPS on %s at %d baud...", port, self.cfg.serial_baud)
                with serial.Serial(port, self.cfg.serial_baud, timeout=1.0) as ser:
                    while not self._stop_event.is_set():
                        raw_line = ser.readline().decode("ascii", errors="ignore")
                        parsed = parse_nmea_sentence(raw_line)
                        if parsed is not None:
                            lat, lon, spd = parsed
                            self.update_fix(lat, lon, source="serial_nmea", speed_kmh=spd)
            except PermissionError as exc:
                logger.error(
                    "Permission denied opening %s (%s). Add your user to 'uucp' (Arch) or 'dialout' (Ubuntu/Debian).",
                    port,
                    exc,
                )
                self._stop_event.wait(5.0)
            except Exception as exc:
                logger.warning("Serial GPS read error on %s (%s); retrying...", port, exc)
                self._stop_event.wait(2.0)

    def _esp32_worker(self) -> None:
        import requests

        logger.info("Polling ESP32-CAM NEO-6M GPS endpoint: %s", self.cfg.esp32_gps_url)
        while not self._stop_event.is_set():
            try:
                resp = requests.get(self.cfg.esp32_gps_url, timeout=2.5)
                if resp.status_code == 200:
                    data = resp.json()
                    rmc = str(data.get("rmc", "") or "")
                    gga = str(data.get("gga", "") or "")
                    parsed = parse_nmea_sentence(rmc) or parse_nmea_sentence(gga)
                    if parsed is not None:
                        lat, lon, spd = parsed
                        self.update_fix(lat, lon, source="esp32_neo6m", speed_kmh=spd)
            except Exception as exc:
                logger.debug("ESP32 GPS poll error (%s): %s", self.cfg.esp32_gps_url, exc)
            self._stop_event.wait(max(0.2, self.cfg.esp32_poll_interval_sec))

    def __enter__(self) -> LocationProvider:
        self.start()
        return self

    def __exit__(self, *_: object) -> None:
        self.stop()
