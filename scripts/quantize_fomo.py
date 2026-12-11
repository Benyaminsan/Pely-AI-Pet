"""Quantize the trained FOMO ONNX to ESP-DL INT8 and emit its C header.

Run after scripts/train_model.py and after installing Espressif ESP-PPQ. The
calibration data is generated from the same card artwork; real OV5640 captures
should be added to calibration before production use.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8", errors="replace")

import torch
from torch.utils.data import DataLoader

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.train_model import GeneratedCardScenes, HEIGHT, WIDTH, read_catalog  # noqa: E402


def write_header(model_path: Path, header_path: Path):
    data = model_path.read_bytes()
    if not data:
        raise ValueError("ESP-DL export is empty")
    if data[:4] not in (b"EDL1", b"EDL2"):
        raise ValueError("Export is not an ESP-DL EDL1/EDL2 model; refusing to embed it")
    header_path.parent.mkdir(parents=True, exist_ok=True)
    with header_path.open("w", encoding="ascii", newline="\n") as f:
        f.write("#pragma once\n#include <cstddef>\n\n")
        f.write("alignas(16) const unsigned char fomo_model_int8[] = {\n")
        for start in range(0, len(data), 16):
            f.write("    " + ", ".join(f"0x{byte:02x}" for byte in data[start:start+16]) + ",\n")
        f.write("};\n")
        f.write("constexpr std::size_t fomo_model_int8_size = sizeof(fomo_model_int8);\n")
    print(f"ESP-DL model: {model_path} ({len(data)} bytes)")
    print(f"C header: {header_path}")


def main():
    parser = argparse.ArgumentParser(description="Export INT8 ESP-DL FOMO model for ESP32-S3")
    parser.add_argument("--calib-steps", type=int, default=32)
    parser.add_argument("--calib-batch", type=int, default=1)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--no-header", action="store_true", help="Do not emit assets/model/fomo_model.h")
    args = parser.parse_args()
    model_dir = ROOT / "models" / "fomo"
    onnx_path = model_dir / "fomo_model.onnx"
    model_dir.mkdir(parents=True, exist_ok=True)
    if not onnx_path.is_file():
        raise FileNotFoundError("Run python scripts/train_model.py first")
    if args.calib_steps < 1 or args.calib_batch != 1:
        parser.error("calib-steps must be positive; ESP-DL calibration uses batch size 1")
    try:
        from esp_ppq.api import espdl_quantize_onnx
    except ImportError as exc:
        raise SystemExit("ESP-PPQ is missing. Install the ESP-DL ESP-PPQ toolchain first.") from exc

    labels = read_catalog()
    calibration = GeneratedCardScenes(labels, max(args.calib_steps, 64), seed=9417)
    loader = DataLoader(calibration, batch_size=1, shuffle=False, num_workers=0)

    def collate_fn(batch):
        return batch[0].to(args.device)

    espdl_path = model_dir / "fomo_model.espdl"
    espdl_quantize_onnx(
        onnx_import_file=str(onnx_path), espdl_export_file=str(espdl_path),
        calib_dataloader=loader, calib_steps=args.calib_steps,
        input_shape=[1, HEIGHT, WIDTH, 3], target="esp32s3", quant_type="w8a8",
        collate_fn=collate_fn, device=args.device, error_report=True,
        skip_export=False, export_test_values=True, verbose=1,
    )
    if not espdl_path.is_file():
        raise RuntimeError("ESP-PPQ completed without producing an .espdl model")
    (model_dir / "labels.json").write_text(json.dumps({"food_ids": labels,
        "background_channel": 0, "input_width": WIDTH, "input_height": HEIGHT,
        "input_channels": "RGB", "normalization": "RGB / 255",
        "output_layout": "NHWC", "output_mode": "softmax_probabilities",
        "synthetic_calibration_only": True}, indent=2) + "\n", encoding="utf-8")
    if not args.no_header:
        write_header(espdl_path, ROOT / "assets" / "model" / "fomo_model.h")


if __name__ == "__main__":
    main()
