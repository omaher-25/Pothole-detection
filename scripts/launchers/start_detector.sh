#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -x ".venv/bin/python" ]; then
  echo "[Setup] Creating virtual environment and installing lightweight runtime..."
  python3 -m venv .venv
  .venv/bin/pip install --upgrade pip
  .venv/bin/pip install -r requirements.txt
fi

echo "Starting Road Pothole Detector..."
echo "Make sure your laptop Wi-Fi is connected to ESP32-POTHOLE-CAM."
(sleep 2 && command -v xdg-open >/dev/null && xdg-open "http://127.0.0.1:8080" >/dev/null 2>&1) &
exec .venv/bin/python scripts/run_live.py \
  --source http://192.168.4.1:81/stream \
  --backend onnx_yolo \
  --model models/pothole_yolov8n.onnx \
  --gps-mode esp32 \
  --web-port 8080
