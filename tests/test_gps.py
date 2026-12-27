"""Tests for NMEA parsing and ESP32-CAM NEO-6M GPS polling."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from pothole_detector.config import GPSConfig
from pothole_detector.gps import LocationProvider, derive_esp32_gps_url, parse_nmea_sentence


def _with_checksum(body: str) -> str:
    cs = 0
    for ch in body:
        cs ^= ord(ch)
    return f"${body}*{cs:02X}"


def test_parse_valid_gpgga_and_gprmc() -> None:
    gga = _with_checksum("GPGGA,123519,2836.8340,N,07712.5400,E,1,08,0.9,216.0,M,46.9,M,,")
    parsed = parse_nmea_sentence(gga)
    assert parsed is not None
    lat, lon, _ = parsed
    assert abs(lat - 28.6139) < 1e-4
    assert abs(lon - 77.2090) < 1e-4

    rmc = _with_checksum("GPRMC,123519,A,2836.8340,N,07712.5400,E,12.0,084.4,230394,003.1,W")
    parsed_rmc = parse_nmea_sentence(rmc)
    assert parsed_rmc is not None
    assert abs(parsed_rmc[2] - (12.0 * 1.852)) < 1e-2


def test_parse_invalid_checksum_returns_none() -> None:
    assert parse_nmea_sentence("$GPGGA,123519,2836.8340,N,07712.5400,E,1,08,0.9,216.0,M,46.9,M,,*00") is None


def test_derive_esp32_gps_url_and_polling() -> None:
    assert derive_esp32_gps_url("http://192.168.43.55:81/stream") == "http://192.168.43.55/gps"
    assert derive_esp32_gps_url("http://192.168.4.1:81/stream") == "http://192.168.4.1/gps"

    gga = _with_checksum("GPGGA,123519,2836.8340,N,07712.5400,E,1,08,0.9,216.0,M,46.9,M,,")
    rmc = _with_checksum("GPRMC,123519,A,2836.8340,N,07712.5400,E,15.0,084.4,230394,003.1,W")

    class _MockESP32Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return

        def do_GET(self) -> None:
            body = json.dumps({"gga": gga, "rmc": rmc, "bytes": 512}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), _MockESP32Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        port = srv.server_address[1]
        cfg = GPSConfig(
            mode="esp32",
            esp32_gps_url=f"http://127.0.0.1:{port}/gps",
            esp32_poll_interval_sec=0.2,
        )
        with LocationProvider(cfg) as provider:
            deadline = time.time() + 3.0
            fix = provider.get_fix()
            while fix.source != "esp32_neo6m" and time.time() < deadline:
                time.sleep(0.05)
                fix = provider.get_fix()

            assert fix.source == "esp32_neo6m"
            assert abs(fix.lat - 28.6139) < 1e-4
            assert abs(fix.lon - 77.2090) < 1e-4
            assert fix.speed_kmh > 25.0
    finally:
        srv.shutdown()
        srv.server_close()
