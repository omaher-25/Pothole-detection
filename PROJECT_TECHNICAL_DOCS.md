# Automated Road Pothole Detection & Mapping — Developer Technical Specification

This document describes the complete hardware, firmware, image/tensor dimensions, AI model, software architecture, algorithms, network protocols, and packaging details for this project.
This document describes the complete hardware, firmware, image/tensor dimensions, AI model, software architecture, algorithms, network protocols, and packaging details for this project.
This document describes the complete hardware, firmware, image/tensor dimensions, AI model, software architecture, algorithms, network protocols, and packaging details for this project.

---

## 1. System Overview & Block Diagram

### High-Level Architecture (Mermaid)

```mermaid
flowchart LR
    subgraph EDGE["Standalone Hardware Unit (Roadside / Vehicle)"]
        CAM["OV2640 Camera Sensor\n640x480 VGA JPEG"]
        GPS["u-blox NEO-6M GPS\nNMEA 9600 baud (UART1)"]
        ESP["AI-Thinker ESP32-CAM\nWi-Fi AP: ESP32-POTHOLE-CAM\nIP: 192.168.4.1"]
        PWR["5V Power Supply\n(Power Bank / Car USB)"]
        PWR --> ESP
        PWR --> GPS
        CAM -->|"D0-D7, VSYNC, HREF, PCLK\n10 MHz XCLK"| ESP
        GPS -->|"TX -> GPIO 14 (RX1)"| ESP
    end

    subgraph LAPTOP["Laptop Processing Pipeline (Python + ONNX Runtime)"]
        STR["MJPEGStreamReader\n(Background Thread)\n8 KB chunks, drops stale frames"]
        GPSP["LocationProvider\n(Background Thread)\nPolls /gps every 1.0s"]
        PRE["preprocess_letterbox()\n640x480 BGR -> 1x3x416x416\nfloat32 [0, 1] RGB"]
        MOD["ONNXYOLODetector\nmodels/pothole_yolov8n.onnx\nCPUExecutionProvider (4 threads)"]
        POST["decode_yolo_onnx() + NMS\nUn-letterbox, Area Filter,\nSeverity Scoring"]
        TRK["PotholeDeduplicator\nmin_confirm=2 frames\nHaversine <= 8.0m / 12.0s"]
        DB["PotholeStore\nSQLite (potholes.db)\n+ Annotated JPGs (Q=88)"]
        REP["ReportGenerator\nHTML + CSV + GeoJSON\n+ Free Google Maps URLs"]
        WEB["LocalWebDashboard\n127.0.0.1:8080\nMJPEG + API + Map + Stop"]

        STR --> PRE --> MOD --> POST --> TRK
        GPSP --> TRK
        TRK -->|"insert / upgrade"| DB
        DB --> REP
        STR -.->|"annotated frame"| WEB
        POST -.->|"boxes + telemetry"| WEB
        GPSP -.->|"live lat/lon"| WEB
        DB <--> WEB
        WEB -->|"POST /api/stop"| TRK
    end

    ESP -->|"Wi-Fi HTTP :81/stream\n(MJPEG)"| STR
    ESP -->|"Wi-Fi HTTP :80/gps\n(JSON NMEA)"| GPSP
    WEB -->|"http://127.0.0.1:8080"| BR["Browser UI\n(Offline Canvas / Online OSM)"]
```

### Text / ASCII Block Diagram

```text
+------------------------------------------+         Wi-Fi (192.168.4.1)          +----------------------------------------------------+
|        STANDALONE EDGE HARDWARE          |                                      |              LAPTOP (Python 3.10+)               |
|                                          |                                      |                                                    |
|  [5V Power Bank / Car USB]               |                                      |  [MJPEGStreamReader] <------- GET :81/stream       |
|         |               |                |   HTTP :81/stream (MJPEG, ~21 KB/f)  |         | (latest BGR 640x480 frame)               |
|         v               v                | -----------------------------------> |         v                                          |
|  [NEO-6M GPS] ---> [ESP32-CAM AI-Thinker]|                                      |  [Letterbox 416x416 float32]                       |
|   9600 baud          (OV2640 Camera)     |   HTTP :80/gps (JSON NMEA, 1 Hz)     |         |                                          |
|   TX -> GPIO 14      Ports 80 & 81       | -----------------------------------> |         v                                          |
|                                          |                                      |  [ONNXYOLODetector] (YOLOv8n ONNX, CPU, 4 threads) |
+------------------------------------------+                                      |         | (1,5,3549) -> NMS -> Severity            |
                                                                                  |         v                                          |
                                                                                  |  [PotholeDeduplicator] <--- [LocationProvider]     |
                                                                                  |   2 frames, 8m radius        ESP32 / Serial / Sim  |
                                                                                  |         |                                          |
                                                                                  |         v                                          |
                                                                                  |  [PotholeStore: SQLite + Annotated JPG Q=88]       |
                                                                                  |         |                                          |
                                                                                  |         +--> [ReportGenerator] -> HTML/CSV/GeoJSON |
                                                                                  |         +--> [LocalWebDashboard] -> 127.0.0.1:8080 |
                                                                                  +----------------------------------------------------+
```

---

## 2. Hardware Components & Bill of Materials

| Component | Model / Spec | Role |
| :--- | :--- | :--- |
| Microcontroller + Camera | **AI-Thinker ESP32-CAM** (ESP32-S, OV2640 sensor, PSRAM) | Captures JPEG video, reads GPS UART, hosts Wi-Fi AP & HTTP servers |
| GPS Module | **u-blox NEO-6M** (GY-NEO6MV2, ceramic antenna, UART `9600` baud) | Provides satellite NMEA sentences (`$GPGGA`/`$GNGGA`, `$GPRMC`/`$GNRMC`) |
| Power Supply | **5V Power Bank / USB Car Adapter** (recommended >= 1A–2A) | Powers ESP32-CAM and NEO-6M reliably (avoids brownouts) |
| USB-to-TTL Programmer | **CP2102 / CH340 / FT232** *(flashing only)* | Used once to upload Arduino firmware (`GPIO 0` tied to `GND`) |
| Processing Laptop | Standard x86_64/ARM laptop (tested on **AMD Ryzen 5 5625U, 12 threads**) | Runs ONNX Runtime CPU inference, GPS tracking, DB, dashboard, reporting |

---

## 3. Complete Wiring & Pinout

### 3.1 NEO-6M GPS → ESP32-CAM (UART1)

| NEO-6M Pin | ESP32-CAM Pin | Firmware Macro | Notes |
| :--- | :--- | :--- | :--- |
| `VCC` | `5V` | — | Uses NEO-6M onboard 3.3V regulator; avoids overloading ESP32 3.3V rail |
| `GND` | `GND` | — | Common ground |
| `TX` | `GPIO 14` | `GPS_RX_PIN` | `9600` baud, `SERIAL_8N1`, 3.3V logic safe |
| `RX` | `GPIO 13` | `GPS_TX_PIN` | Optional (read-only GPS use does not require TX from ESP32) |

> **Why GPIO 14 & 13?** The firmware does not initialize `SD_MMC`, so these pins are free and avoid camera pins as well as boot-strapping pins (`GPIO 0`, `GPIO 2`, `GPIO 12`).

### 3.2 OV2640 Camera → AI-Thinker ESP32-CAM Pinout

From [`esp32_cam/esp32_pothole_cam/esp32_pothole_cam.ino`](esp32_cam/esp32_pothole_cam/esp32_pothole_cam.ino):

| Camera Signal | ESP32 GPIO | Camera Signal | ESP32 GPIO |
| :--- | :--- | :--- | :--- |
| `PWDN` | `32` | `Y5 (D3)` | `21` |
| `RESET` | `-1` (unused) | `Y6 (D4)` | `36` |
| `XCLK` | `0` | `Y7 (D5)` | `39` |
| `SIOD (SDA)` | `26` | `Y8 (D6)` | `34` |
| `SIOC (SCL)` | `27` | `Y9 (D7)` | `35` |
| `Y2 (D0)` | `5` | `VSYNC` | `25` |
| `Y3 (D1)` | `18` | `HREF` | `23` |
| `Y4 (D2)` | `19` | `PCLK` | `22` |
| Status LED (red, active LOW) | `33` | — | — |

### 3.3 Flashing-Only Connection
- Connect `GPIO 0` → `GND` and press `RST` to enter bootloader mode.
- Remove `GPIO 0` → `GND` after upload and press `RST` to boot normally.
- Arduino IDE settings: Board **`AI Thinker ESP32-CAM`**, Partition **`Huge APP (3MB No OTA / 1MB SPIFFS)`**, Serial Monitor **`115200` baud**.

---

## 4. Camera & Streaming Specifications

Configured in `initializeCamera()` and `stream_handler()` inside [`esp32_cam/esp32_pothole_cam/esp32_pothole_cam.ino`](esp32_cam/esp32_pothole_cam/esp32_pothole_cam.ino):

| Parameter | With PSRAM (Normal) | Without PSRAM (Fallback) |
| :--- | :--- | :--- |
| Sensor | OV2640 | OV2640 |
| Pixel Format | `PIXFORMAT_JPEG` | `PIXFORMAT_JPEG` |
| Frame Size Enum | `FRAMESIZE_VGA` | `FRAMESIZE_CIF` |
| Resolution (W × H) | **640 × 480** | **352 × 288** |
| JPEG Quality (`0–63`, lower = higher quality) | **14** | **16** |
| XCLK Frequency | **10 MHz** (`10000000 Hz`) | **10 MHz** (`10000000 Hz`) |
| Frame Buffer Count (`fb_count`) | **1** | **1** |
| Frame Buffer Location | `CAMERA_FB_IN_PSRAM` | `CAMERA_FB_IN_DRAM` |
| Grab Mode | `CAMERA_GRAB_WHEN_EMPTY` | `CAMERA_GRAB_WHEN_EMPTY` |
| LEDC Timer / Channel | `LEDC_TIMER_0` / `LEDC_CHANNEL_0` | `LEDC_TIMER_0` / `LEDC_CHANNEL_0` |
| Transport | HTTP `multipart/x-mixed-replace` | HTTP `multipart/x-mixed-replace` |
| Part Boundary | `123456789000000000000987654321` | `123456789000000000000987654321` |
| Wi-Fi Power Save | Disabled (`WiFi.setSleep(false)`) | Disabled (`WiFi.setSleep(false)`) |
| Wi-Fi Persistence | Disabled (`WiFi.persistent(false)`) | Disabled (`WiFi.persistent(false)`) |

### Firmware Wi-Fi Modes
- **`USE_AP_MODE 1` (Active Default):** Standalone SoftAP
  - SSID: `ESP32-POTHOLE-CAM`
  - Password: `12345678`
  - IP: `192.168.4.1` (retries once after `WIFI_OFF` if first `softAP()` fails)
- **`USE_AP_MODE 0`:** Station mode connecting to `WIFI_SSID` / `WIFI_PASS` (keeps laptop internet online for live OpenStreetMap tiles).

> **Why `10 MHz` XCLK and `fb_count = 1`?** Avoids `cam_hal: fb-ovf` DMA overflow messages and keeps memory/bandwidth stable while streaming MJPEG and polling GPS concurrently.

---

## 5. Image Sizes, Formats & Tensor Shapes (End-to-End)

| Pipeline Stage | Resolution / Tensor Shape | Color / Format | Data Type | Typical Size per Frame |
| :--- | :--- | :--- | :--- | :--- |
| **1. ESP32-CAM → Wi-Fi** | `640 × 480` (VGA) | Compressed JPEG (`q=14`) | `uint8` bytes | **~12–33 KB** (measured avg **~21.0 KB** across saved `640×480` captures in `reports/snapshots/`) |
| **2. Python `MJPEGStreamReader` recv buffer** | Stream chunks | Raw HTTP multipart bytes | `bytearray` | `8192` bytes/chunk; scans `0xFF 0xD8` (SOI) to `0xFF 0xD9` (EOI), discards older complete JPEGs |
| **3. OpenCV `cv2.imdecode`** | `(480, 640, 3)` | **BGR** (uncompressed) | `uint8` | `921,600` bytes (`900 KB` in RAM) |
| **4. `preprocess_letterbox()`** | Scaled `416 × 312` padded to **`416 × 416`** (`pad_x=0`, `pad_y=52`, pad value `114`, `scale=0.65`) | **RGB**, NCHW, normalized `[0.0, 1.0]` | `float32` | **`(1, 3, 416, 416)`** = `2,076,672` bytes (`~1.98 MB`) |
| **5. ONNX Model Output** | **`(1, 5, 3549)`** | `[cx, cy, w, h, class_score]` per anchor | `float32` | `70,980` bytes (`~69.3 KB`) |
| **6. `decode_yolo_onnx()` + NMS** | Mapped back to `640 × 480` | Pixel `(x1, y1, x2, y2, conf)` | Python `tuple` | Filtered by `conf`, `iou`, `min/max_box_area_ratio` |
| **7. Saved Evidence Snapshot** (`storage.py`) | `640 × 480` (annotated boxes + labels) | JPEG (`cv2.IMWRITE_JPEG_QUALITY = 88`) | `uint8` file | **~11.7–33.3 KB** (avg **`20,997` bytes** in `reports/snapshots/`; `.ppm` fallback if `cv2` absent) |
| **8. Live Web Dashboard Stream** (`web.py`) | `640 × 480` (annotated) | JPEG (`cv2.IMWRITE_JPEG_QUALITY = 80`) | `uint8` stream | Served via `/stream.mjpg` (or `/frame.jpg` fallback) |

> **Training Dataset Input Images:** The dataset inside `data/` is **not** required to be pre-resized; Ultralytics resizes all input images to `416 × 416` during training and export. Inference likewise accepts any `H × W × 3` BGR frame via letterboxing.

---

## 6. AI Detection Model & Training Specification

### 6.1 Deployed Runtime Model (`models/pothole_yolov8n.onnx`)

| Property | Value |
| :--- | :--- |
| Architecture | **YOLOv8n** (Ultralytics `8.4.235`, fused Detect head) |
| File Path | `models/pothole_yolov8n.onnx` |
| File Size | **`12,649,137` bytes (`12.06 MB`)** |
| Layers / Parameters / Compute | `73` fused layers / **`3,132,707` parameters** / **`3.6 GFLOPs`** |
| ONNX Opset | `12` (`ai.onnx`) |
| Input Name & Shape | `images`: `[1, 3, 416, 416]` (`float32`, RGB `[0, 1]`, static batch `1`) |
| Output Name & Shape | `output0`: `[1, 5, 3549]` (`float32`, `stride=32`, `end2end=False`) |
| Classes | `nc = 1` → `{0: 'pothole'}` |
| Inference Runtime | `onnxruntime` (`CPUExecutionProvider`, `ORT_ENABLE_ALL`, `intra_op_num_threads = 4`) |
| Measured CPU Throughput | **16.8 FPS** (`0.60 s` for 10 test images on AMD Ryzen 5 5625U CPU) |

*(Anchor count `3549` at `416 × 416` comes from YOLOv8's 3 detection heads: `52×52 + 26×26 + 13×13 = 2704 + 676 + 169 = 3549`.)*

### 6.2 Training Configuration & Recorded Metrics (`runs/detect/runs/detect/yolov8n_cpu-2/`)

| Parameter / Metric | Value |
| :--- | :--- |
| Base Weights | `yolov8n.pt` (COCO pretrained) |
| Dataset Split (`data/data.yaml`) | **71 train / 20 val / 10 test** images (101 total) |
| Epochs / Batch / Image Size | `100` epochs / `batch=4` / `imgsz=416` |
| Optimizer / Initial LR | `AdamW` / `lr0=0.001` (`patience=0`, `close_mosaic=10`) |
| Training Device & Duration | `cpu` (`workers=2`), **`986.1 s` (~16.4 min)** |
| **Best Validation `mAP@50`** (epoch 24) | **`0.6176`** (`P = 0.68902`, `R = 0.625`, `mAP@50-95 = 0.31204`) |
| **Final Epoch Metrics** (epoch 100) | `mAP@50 = 0.55053`, `mAP@50-95 = 0.31815`, `P = 0.66177`, `R = 0.4375` |
| Export Command | `best.pt` → `export(format="onnx", imgsz=416, simplify=False, opset=12)` |

---

## 7. Core Algorithms & Data Formats

### 7.1 NMEA GPS Parsing (`src/pothole_detector/gps.py`)
- Supports **`$GPGGA`/`$GNGGA`** (requires fix quality != `'0'`) and **`$GPRMC`/`$GNRMC`** (requires status == `'A'`; converts knots → km/h via `× 1.852`).
- Validates optional `*XX` XOR checksum.
- Converts `ddmm.mmmm` / `dddmm.mmmm` to signed decimal degrees (`S`/`W` negative).
- Modes:
  - **`esp32` (default):** Polls `http://<esp32-host>/gps` every `1.0 s` (`timeout=2.5 s`); auto-derives URL from `--source`.
  - **`serial`:** Auto-detects USB-TTL adapter (`ttyUSB*` / `ttyACM*` / VID) at `9600` baud.
  - **`simulated`:** Loops ~400m synthetic path around `static_lat`/`static_lon` (or CSV `route_file`).
  - **`static`:** Fixed coordinates.
- If a live fix is missing or older than `max_fix_age_sec` (`15.0 s`), falls back to `(static_lat, static_lon)` with `source="fallback_static"`.

### 7.2 Deduplication (`src/pothole_detector/tracker.py`)
- **Temporal confirmation:** Requires `min_confirm_frames = 2` consecutive frames with >= 1 detection before logging (rejects single-frame flicker).
- **Best detection per frame:** Picks `max(detections, key=lambda d: (d.confidence, d.area_ratio))`.
- **Spatial + temporal merge:** Computes WGS84 Haversine distance (`R = 6,371,000 m`). If within `dedup_radius_meters = 8.0 m` **and** `dedup_cooldown_sec = 12.0 s`:
  - **Upgrade:** If `best.confidence > entry.best_confidence + 0.05`, updates DB record and replaces snapshot with clearer capture.
  - **Ignore:** Otherwise suppresses duplicate entry.
- In-memory tracking ring keeps up to `500` entries (trims to last `250`).

### 7.3 Severity Scoring (`src/pothole_detector/model/postprocess.py`)
```python
weighted = area_ratio * (0.7 + 0.3 * confidence)
# HIGH   if weighted >= 0.045
# MEDIUM if weighted >= 0.015
# LOW    otherwise
```
Where `area_ratio = (box_width * box_height) / (frame_width * frame_height)`, constrained to `[0.002, 0.65]` (`0.2%` to `65%` of frame area).

### 7.4 SQLite Schema (`reports/potholes.db`, thread-safe via `threading.Lock`)
```sql
CREATE TABLE IF NOT EXISTS potholes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    detected_at TEXT NOT NULL,      -- Local ISO-8601 timestamp
    latitude REAL NOT NULL,
    longitude REAL NOT NULL,
    severity TEXT NOT NULL,         -- LOW | MEDIUM | HIGH
    confidence REAL NOT NULL,
    area_ratio REAL NOT NULL,
    gps_source TEXT NOT NULL,       -- esp32_neo6m | serial_nmea | simulated | static | fallback_static
    snapshot_path TEXT NOT NULL     -- Relative path, e.g. snapshots/pothole_1797239790492.jpg
);
```

### 7.5 Exported Artifacts & Free Map Links
- **Auto-saved** immediately on every `insert`/`upgrade`, every `30.0 s`, on `POST /api/stop`, and on shutdown:
  - `reports/pothole_report.html` — Executive HTML report with SVG donut chart, severity bar, priority list, table/card toggle, lightbox modal, print-to-PDF CSS, Leaflet+OSM map (with offline Canvas fallback).
  - `reports/potholes.csv` — Columns: `id, detected_at, latitude, longitude, severity, confidence, area_ratio, gps_source, snapshot_path, google_maps_url`.
  - `reports/potholes.geojson` — Standard `FeatureCollection` of `[longitude, latitude]` GeoJSON `Point` features.
- **Free Google Maps URLs (no API key required):**
  - Pin: `https://www.google.com/maps?q={lat:.6f},{lon:.6f}`
  - Route (up to 10 evenly sampled stops): `https://www.google.com/maps/dir/{lat1},{lon1}/{lat2},{lon2}/...`

---

## 8. Network Ports & HTTP API Endpoints

### 8.1 ESP32-CAM (`192.168.4.1` in AP mode)

| Port & Path | Method | Content-Type | Response |
| :--- | :--- | :--- | :--- |
| `:80/` | `GET` | `application/json` | `{"device":"esp32-pothole-cam","camera_ok":true,"camera_err":"0x0","stream_port":81,"stream_path":"/stream","gps_path":"/gps"}` |
| `:80/gps` | `GET` | `application/json` | `{"gga":"$GPGGA,...","rmc":"$GPRMC,...","bytes":1234}` |
| `:81/stream` | `GET` | `multipart/x-mixed-replace` | Continuous MJPEG frames (`503` if camera failed init) |

### 8.2 Laptop Local Web Dashboard (`127.0.0.1:8080`, `src/pothole_detector/web.py`)

| Path | Method | Content-Type | Description |
| :--- | :--- | :--- | :--- |
| `/` | `GET` | `text/html` | Live dashboard UI (auto-polls `/api/data` every `2 s`) |
| `/api/data` | `GET` | `application/json` | `{live, telemetry: {backend, fps, frames, lat, lon, gps_source}, summary: {total, high, medium, low, avg_conf}, route_url, potholes: [...]}` |
| `/stream.mjpg` | `GET` | `multipart/x-mixed-replace` | Live annotated JPEG stream (`Connection: close`, waits up to `2.5 s` for first frame) |
| `/frame.jpg` | `GET` | `image/jpeg` / `204` | Latest single annotated JPEG frame (JS fallback if MJPEG fails twice) |
| `/snapshots/<file>` | `GET` | `image/jpeg` (etc.) | Serves saved evidence snapshots (path-traversal protected via `is_relative_to`) |
| `/download/csv` | `GET` | `text/csv` | Fresh attachment download (`potholes.csv`) |
| `/download/geojson` | `GET` | `application/geo+json` | Fresh attachment download (`potholes.geojson`) |
| `/download/html` | `GET` | `text/html` | Fresh attachment download (`pothole_report.html`) |
| `/api/stop` | `POST` | `application/json` | Sets `pipeline_stop_requested = True`, writes final report, returns `{"status":"stopping","total":N}` |

---

## 9. Configuration Defaults & CLI Reference

### `src/pothole_detector/config.py`

| Dataclass | Field | Default |
| :--- | :--- | :--- |
| `StreamConfig` | `source` | `"http://192.168.4.1:81/stream"` |
| | `connect_timeout_sec` / `read_timeout_sec` | `5.0` / `5.0` |
| | `reconnect_delay_sec` / `max_reconnects` | `1.5` / `0` (unlimited) |
| | `frame_skip` | `1` |
| `DetectorConfig` | `backend` | `"onnx_yolo"` (`"onnx_yolo"` \| `"heuristic"`) |
| | `model_path` | `Path("models/pothole_yolov8n.onnx")` |
| | `input_size` | `416` |
| | `conf_threshold` / `iou_threshold` | `0.35` / `0.45` |
| | `min_box_area_ratio` / `max_box_area_ratio` | `0.002` / `0.65` |
| | `num_threads` | `4` |
| `GPSConfig` | `mode` | `"esp32"` (`"esp32"` \| `"serial"` \| `"simulated"` \| `"static"`) |
| | `serial_port` / `serial_baud` | `"auto"` / `9600` |
| | `esp32_gps_url` / `esp32_poll_interval_sec` | `"http://192.168.4.1/gps"` / `1.0` |
| | `static_lat` / `static_lon` / `max_fix_age_sec` | `28.6139` / `77.2090` / `15.0` |
| `TrackerConfig` | `dedup_radius_meters` / `dedup_cooldown_sec` / `min_confirm_frames` | `8.0` / `12.0` / `2` |
| `ReportConfig` | `output_dir` / `db_name` / `snapshots_subdir` | `Path("reports")` / `"potholes.db"` / `"snapshots"` |
| | `save_annotated_snapshots` / `auto_export_interval_sec` | `True` / `30.0` |
| `WebConfig` | `enabled` / `host` / `port` | `True` / `"127.0.0.1"` / `8080` |

### Main CLI (`scripts/run_live.py`)
```bash
python scripts/run_live.py \
  --source http://192.168.4.1:81/stream \
  --backend onnx_yolo \
  --model models/pothole_yolov8n.onnx \
  --input-size 416 \
  --conf 0.35 \
  --gps-mode esp32 \
  --esp32-gps-url auto \
  --dedup-radius 8.0 \
  --output-dir reports \
  --web-host 127.0.0.1 \
  --web-port 8080
```
Additional flags: `--serial-port auto`, `--lat`, `--lon`, `--no-web`, `--show`, `--max-frames 0`.

Standalone report viewer: `python scripts/serve_web.py --output-dir reports --host 127.0.0.1 --port 8080`.

---

## 10. Repository Structure

```text
Potholes_detection/
├── esp32_cam/esp32_pothole_cam/
│   └── esp32_pothole_cam.ino      # AI-Thinker ESP32-CAM + NEO-6M firmware
├── models/
│   └── pothole_yolov8n.onnx       # Trained YOLOv8n ONNX model (12.06 MB)
├── src/pothole_detector/
│   ├── __init__.py                # Package exports
│   ├── config.py                  # Dataclass configurations
│   ├── stream.py                  # Threaded MJPEG & OpenCV stream readers
│   ├── gps.py                     # NMEA parser, ESP32/serial/sim/static GPS
│   ├── tracker.py                 # Haversine spatial/temporal deduplicator
│   ├── storage.py                 # Thread-safe SQLite + annotated snapshots
│   ├── reporter.py                # HTML (SVG/Leaflet/offline plot), CSV, GeoJSON
│   ├── web.py                     # Live local HTTP dashboard + MJPEG + /api/stop
│   ├── pipeline.py                # Main orchestration loop
│   └── model/
│       ├── __init__.py
│       ├── detector.py            # ONNXYOLODetector + OpenCVHeuristicDetector
│       └── postprocess.py         # Letterbox, NMS, YOLO decode, severity
├── scripts/
│   ├── run_live.py                # Live detection CLI
│   ├── serve_web.py               # Standalone report browser CLI
│   ├── train_yolo.py              # Reusable YOLO training & ONNX export script
│   ├── package_client.py          # Builds dist/pothole_detector_client.zip
│   └── launchers/                 # start_detector.{bat,sh}, view_reports.{bat,sh}
├── tests/                         # 12 pytest unit/integration tests
├── dist/pothole_detector_client.zip  # Clean handover bundle (10.87 MB)
├── requirements.txt               # Lightweight runtime dependencies
├── pyproject.toml                 # Package metadata & pytest config
├── README.md                      # Developer quick-start
├── CLIENT_GUIDE.md                # Non-technical Windows client manual
└── PROJECT_TECHNICAL_DOCS.md      # This file
```

*(Local training/runtime folders `data/`, `runs/`, `train.py`, `uv.lock`, `.venv/`, and `reports/` are excluded from `dist/pothole_detector_client.zip`.)*

---

## 11. Dependencies & Client Deployment

### Runtime Dependencies (`requirements.txt` — Python >= 3.10, no PyTorch required)
- `numpy>=1.26`
- `onnxruntime>=1.17`
- `opencv-python>=4.9`
- `requests>=2.31`
- `Jinja2>=3.1`
- `pyserial>=3.5`

### Optional Training / Dev Dependencies (`pyproject.toml`)
- Train: `torch>=2.2`, `torchvision>=0.17`, `ultralytics>=8.3`
- Dev: `pytest>=8.0`

### Client Handover Bundle (`scripts/package_client.py`)
- Output: **`dist/pothole_detector_client.zip`** (`11,401,256` bytes / **`10.87 MB`**, `23` files).
- Windows launcher (`start_detector.bat`):
  1. Searches `py -3.12`, `py -3.11`, `py -3.10`, `py -3.13`, `py -3`, `python` (avoids Windows Store stub).
  2. Auto-installs Python 3.12 via `winget` if absent.
  3. Creates `.venv`, runs `python.exe -m pip install -r requirements.txt` (requires internet once).
  4. Automatically creates Desktop shortcuts: **`Road Pothole Detector.lnk`** and **`View Pothole Reports.lnk`**.
  5. Opens `http://127.0.0.1:8080` and runs `scripts\run_live.py` with default ESP32-CAM + ONNX + NEO-6M settings.
