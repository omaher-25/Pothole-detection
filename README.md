# Automated Road Pothole Detection & Mapping (ESP32-CAM + NEO-6M GPS)

A lightweight, real-time road pothole detection system that streams live road footage and NEO-6M GPS from an **ESP32-CAM** over Wi-Fi to a laptop, runs a fast CPU-friendly **YOLOv8n ONNX** model, deduplicates repeated frames using GPS proximity, and automatically generates:

1. **Live Local Web Dashboard** (`http://127.0.0.1:8080`) with live annotated video, real-time map (OpenStreetMap when online, automatic coordinate plot when offline), KPIs, and one-click **Finish & Save Report**.
2. **Visual Inspection Report** (`reports/pothole_report.html`) with severity donut chart, priority repair list, photo cards / table view, printable PDF layout, and **free Google Maps pin & route links**.
3. **CSV & GeoJSON Exports** (`reports/potholes.csv`, `reports/potholes.geojson`).
4. **SQLite Evidence Database** (`reports/potholes.db`) + annotated snapshots (`reports/snapshots/`).

---

## Hardware Wiring (Standalone ESP32-CAM + NEO-6M)

| NEO-6M Pin | ESP32-CAM Pin |
| :--- | :--- |
| **VCC** | **5V** |
| **GND** | **GND** |
| **TX** | **GPIO 14** |
| **RX** | **GPIO 13** *(optional)* |

1. Open [`esp32_cam/esp32_pothole_cam/esp32_pothole_cam.ino`](esp32_cam/esp32_pothole_cam/esp32_pothole_cam.ino) in Arduino IDE (`AI Thinker ESP32-CAM`, `Huge APP (3MB No OTA/1MB SPIFFS)`).
2. Flash and remove `GPIO 0 → GND`. By default (`USE_AP_MODE 1`), the ESP32-CAM hosts **`ESP32-POTHOLE-CAM`** (`12345678`) at `192.168.4.1`.

---

## Quick Start

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Run live detection + local web dashboard
python scripts/run_live.py --source http://192.168.4.1:81/stream
```
Open **http://127.0.0.1:8080** in your browser.

To browse saved reports anytime without the camera:
```bash
python scripts/serve_web.py --output-dir reports --port 8080
```

To build a clean client handover zip (`dist/pothole_detector_client.zip`):
```bash
python scripts/package_client.py
```

---

## Running Unit Tests
```bash
pytest -v
```
