#!/usr/bin/env python3
"""Train an ultra-lightweight YOLO11n / YOLOv8n pothole model and export to ONNX.

Usage:
    python scripts/train_yolo.py --data path/to/potholes/data.yaml --epochs 50 --imgsz 416
"""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Train lightweight YOLO Nano pothole detector & export ONNX.")
    parser.add_argument("--data", required=True, help="Path to YOLO data.yaml (with train/val splits & 'pothole' class).")
    parser.add_argument("--base-weights", default="yolo11n.pt", help="Pretrained nano weights (yolo11n.pt or yolov8n.pt).")
    parser.add_argument("--epochs", type=int, default=50, help="Training epochs.")
    parser.add_argument("--imgsz", type=int, default=416, help="Input resolution (320 or 416 for fast CPU inference).")
    parser.add_argument("--batch", type=int, default=16, help="Batch size.")
    parser.add_argument("--output", default="models/pothole_yolov8n.onnx", help="Destination ONNX model path.")
    parser.add_argument("--device", default="auto", help="Training device ('auto', 'cpu', '0').")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    try:
        from ultralytics import YOLO  # type: ignore
    except ImportError as exc:
        raise SystemExit(
            "ultralytics is required for training. Install with: pip install ultralytics torch torchvision"
        ) from exc

    device = None if args.device == "auto" else args.device
    model = YOLO(args.base_weights)
    results = model.train(
        data=args.data,
        epochs=args.epochs,
        imgsz=args.imgsz,
        batch=args.batch,
        device=device,
        project="runs/pothole_train",
        name="nano",
        exist_ok=True,
        # Augmentations helpful for ESP32-CAM road footage
        hsv_v=0.35,
        degrees=5.0,
        fliplr=0.5,
        mosaic=0.8,
    )

    best_pt = Path(results.save_dir) / "weights" / "best.pt"
    best_model = YOLO(str(best_pt))
    exported_path = Path(best_model.export(format="onnx", imgsz=args.imgsz, simplify=True, opset=12))

    dest = Path(args.output)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(exported_path, dest)
    print(f"Exported lightweight ONNX model to: {dest}")


if __name__ == "__main__":
    main()
