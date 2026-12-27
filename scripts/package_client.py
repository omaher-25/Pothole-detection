#!/usr/bin/env python3
"""Build a clean, lightweight client handover zip excluding dev venv, training data, and logs."""

from __future__ import annotations

import os
import shutil
import stat
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST_DIR = ROOT / "dist"
BUNDLE_NAME = "pothole_detector_client"
BUNDLE_DIR = DIST_DIR / BUNDLE_NAME
ZIP_PATH = DIST_DIR / f"{BUNDLE_NAME}.zip"


def _copy_clean_tree(src: Path, dst: Path) -> None:
    def _ignore(_dir: str, names: list[str]) -> set[str]:
        return {n for n in names if n == "__pycache__" or n.endswith((".pyc", ".pyo", ".egg-info"))}

    shutil.copytree(src, dst, ignore=_ignore)


def build_client_bundle() -> Path:
    if BUNDLE_DIR.exists():
        shutil.rmtree(BUNDLE_DIR)
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    BUNDLE_DIR.mkdir(parents=True, exist_ok=True)

    model_src = ROOT / "models" / "pothole_yolov8n.onnx"
    if not model_src.exists():
        raise FileNotFoundError(f"Trained ONNX model not found at {model_src}")

    # Core runtime files
    _copy_clean_tree(ROOT / "src" / "pothole_detector", BUNDLE_DIR / "src" / "pothole_detector")
    (BUNDLE_DIR / "scripts").mkdir(exist_ok=True)
    shutil.copy2(ROOT / "scripts" / "run_live.py", BUNDLE_DIR / "scripts" / "run_live.py")
    shutil.copy2(ROOT / "scripts" / "serve_web.py", BUNDLE_DIR / "scripts" / "serve_web.py")

    (BUNDLE_DIR / "models").mkdir(exist_ok=True)
    shutil.copy2(model_src, BUNDLE_DIR / "models" / "pothole_yolov8n.onnx")

    _copy_clean_tree(ROOT / "esp32_cam", BUNDLE_DIR / "esp32_cam")

    for filename in ("requirements.txt", "pyproject.toml", "CLIENT_GUIDE.md"):
        shutil.copy2(ROOT / filename, BUNDLE_DIR / filename)

    # 1-click launchers at root of client bundle
    launchers_dir = ROOT / "scripts" / "launchers"
    for launcher in launchers_dir.iterdir():
        dest = BUNDLE_DIR / launcher.name
        shutil.copy2(launcher, dest)
        if launcher.suffix == ".sh":
            os.chmod(dest, os.stat(dest).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    (BUNDLE_DIR / "reports").mkdir(exist_ok=True)

    # Write zip archive preserving permissions
    if ZIP_PATH.exists():
        ZIP_PATH.unlink()
    with zipfile.ZipFile(ZIP_PATH, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(BUNDLE_DIR.rglob("*")):
            rel = path.relative_to(DIST_DIR)
            if path.is_dir():
                continue
            zf.write(path, rel)

    shutil.rmtree(BUNDLE_DIR)
    return ZIP_PATH


def main() -> None:
    zip_path = build_client_bundle()
    size_mb = zip_path.stat().st_size / (1024 * 1024)
    print(f"Created clean client package: {zip_path} ({size_mb:.2f} MB)")


if __name__ == "__main__":
    main()
