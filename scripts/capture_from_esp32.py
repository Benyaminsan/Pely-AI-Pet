"""
Capture dataset kartu makanan untuk model FOMO (ESP32-S3 + OV5640).

Mendukung 2 sumber:
  1. Webcam laptop dengan simulasi karakteristik sensor OV5640 (default)
  2. Langsung dari ESP32-S3 OV5640 via HTTP (/capture)

Contoh penggunaan:
  # Capture dari webcam laptop (simulasi OV5640 96x96, tekan SPACE untuk foto):
  python scripts/capture_from_esp32.py --class rice_egg --count 60

  # Capture otomatis setiap 0.8 detik dari webcam:
  python scripts/capture_from_esp32.py --class rice_egg --count 60 --auto --delay 0.8

  # Capture langsung dari ESP32-S3 via WiFi:
  python scripts/capture_from_esp32.py --source esp32 --ip 192.168.1.42 --class rice_egg --count 60
"""

import argparse
import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np
import requests

ROOT_DIR = Path(__file__).resolve().parent.parent
CATALOG_PATH = ROOT_DIR / "data" / "food_catalog.json"
SAVE_ROOT = ROOT_DIR / "data" / "foods"

DEFAULT_CLASSES = ["rice_egg", "fried_chicken", "noodles", "apple", "milk"]


def load_valid_classes() -> list[str]:
    """Muat daftar kelas makanan dari food_catalog.json + background."""
    classes = list(DEFAULT_CLASSES)
    if CATALOG_PATH.exists():
        try:
            with open(CATALOG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            loaded = [item["id"] for item in data.get("foods", []) if "id" in item]
            if loaded:
                classes = loaded
        except (OSError, json.JSONDecodeError):
            pass
    if "background" not in classes:
        classes.append("background")
    return classes


def get_next_index(save_dir: Path, class_name: str) -> int:
    """Cari nomor urut berikutnya berdasarkan file .jpg yang sudah ada."""
    existing = list(save_dir.glob(f"{class_name}_*.jpg"))
    max_idx = 0
    for p in existing:
        try:
            num = int(p.stem.rsplit("_", 1)[-1])
            max_idx = max(max_idx, num)
        except ValueError:
            pass
    return max_idx + 1


def center_crop_square(frame: np.ndarray) -> np.ndarray:
    """Crop frame ke rasio 1:1 di bagian tengah agar tidak gepeng saat di-resize."""
    h, w = frame.shape[:2]
    side = min(h, w)
    y1 = (h - side) // 2
    x1 = (w - side) // 2
    return frame[y1 : y1 + side, x1 : x1 + side]


def simulate_ov5640(frame: np.ndarray, size: int, enable_sim: bool = True) -> np.ndarray:
    """
    Simulasikan karakteristik kamera OV5640:
      - Crop 1:1 & downscale ke resolusi target (default 96x96 untuk FOMO)
      - Sedikit soft focus (lensa fixed-focus)
      - Saturasi sedikit turun + tone agak warm
      - Sedikit sensor grain / Gaussian noise
    """
    cropped = center_crop_square(frame)
    resized = cv2.resize(cropped, (size, size), interpolation=cv2.INTER_AREA)

    if not enable_sim:
        return resized

    # 1. Fixed-focus softness ringan
    img = cv2.GaussianBlur(resized, (3, 3), 0.55)

    # 2. Penyesuaian saturasi & brightness (khas sensor OV5640)
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV).astype(np.float32)
    hsv[:, :, 1] *= 0.88  # Sedikit kurangi saturasi
    hsv[:, :, 2] *= 0.97  # Sedikit redupkan exposure
    hsv = np.clip(hsv, 0, 255).astype(np.uint8)
    img = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR).astype(np.float32)

    # 3. Warm white-balance tint (BGR: kurangi biru, naikkan merah tipis)
    img[:, :, 0] *= 0.94  # Blue
    img[:, :, 2] *= 1.04  # Red

    # 4. Sensor noise / grain ringan
    noise = np.random.normal(0.0, 4.0, img.shape).astype(np.float32)
    img = np.clip(img + noise, 0, 255).astype(np.uint8)
    return img


def save_jpeg(img: np.ndarray, path: Path, quality: int) -> bool:
    """Simpan gambar dengan kualitas JPEG tertentu untuk meniru kompresi ESP32."""
    ok, encoded = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        return False
    path.write_bytes(encoded.tobytes())
    return True


def capture_from_webcam(
    class_name: str,
    count: int,
    delay: float,
    size: int,
    camera_index: int,
    enable_sim: bool,
    auto_mode: bool,
    jpeg_quality: int,
) -> None:
    """Capture gambar dari webcam laptop dengan preview langsung."""
    save_dir = SAVE_ROOT / class_name / "raw"
    save_dir.mkdir(parents=True, exist_ok=True)

    next_idx = get_next_index(save_dir, class_name)

    cap = cv2.VideoCapture(camera_index, cv2.CAP_DSHOW)
    if not cap.isOpened():
        cap = cv2.VideoCapture(camera_index)
    if not cap.isOpened():
        print(f"[ERROR] Tidak bisa membuka webcam pada index {camera_index}.")
        sys.exit(1)

    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)

    print(f"[INFO] Sumber       : Laptop Webcam (index {camera_index})")
    print(f"[INFO] Simulasi     : {'OV5640 ON' if enable_sim else 'OFF'} ({size}x{size}, JPEG Q={jpeg_quality})")
    print(f"[INFO] Target       : {count} gambar -> {save_dir}")
    print(f"[INFO] Kontrol      : [SPACE] Capture | [A] Toggle Auto | [Q/ESC] Keluar\n")

    saved = 0
    last_auto_time = time.time()
    flash_frames = 0

    try:
        while saved < count:
            ret, frame = cap.read()
            if not ret or frame is None:
                time.sleep(0.02)
                continue

            frame = cv2.flip(frame, 1)
            processed = simulate_ov5640(frame, size=size, enable_sim=enable_sim)

            now = time.time()
            should_capture = False

            if auto_mode and (now - last_auto_time) >= delay:
                should_capture = True
                last_auto_time = now

            # Siapkan tampilan preview
            display = frame.copy()
            h, w = display.shape[:2]
            side = min(h, w)
            x1, y1 = (w - side) // 2, (h - side) // 2
            cv2.rectangle(display, (x1, y1), (x1 + side, y1 + side), (0, 255, 120), 2)

            # Tampilkan inset hasil simulasi OV5640 di pojok kanan atas
            preview_box = 144
            inset = cv2.resize(processed, (preview_box, preview_box), interpolation=cv2.INTER_NEAREST)
            display[12 : 12 + preview_box, w - preview_box - 12 : w - 12] = inset
            cv2.rectangle(
                display,
                (w - preview_box - 12, 12),
                (w - 12, 12 + preview_box),
                (0, 200, 255),
                2,
            )
            cv2.putText(
                display,
                f"OV5640 {size}x{size}",
                (w - preview_box - 12, 12 + preview_box + 18),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.45,
                (0, 200, 255),
                1,
            )

            mode_label = "AUTO" if auto_mode else "MANUAL"
            cv2.putText(
                display,
                f"Class: {class_name} | {saved}/{count} | {mode_label}",
                (14, 28),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.65,
                (255, 255, 255),
                2,
            )
            cv2.putText(
                display,
                "[SPACE] Capture  [A] Auto  [Q] Quit",
                (14, h - 16),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                (220, 220, 220),
                1,
            )

            if flash_frames > 0:
                display[:, :] = 255
                flash_frames -= 1

            cv2.imshow("Capture Dataset (OV5640 Sim)", display)
            key = cv2.waitKey(1) & 0xFF

            if key in (ord("q"), ord("Q"), 27):  # Q atau ESC
                break
            elif key == ord(" "):
                should_capture = True
            elif key in (ord("a"), ord("A")):
                auto_mode = not auto_mode
                last_auto_time = time.time()
                print(f"[INFO] Mode diubah ke: {'AUTO' if auto_mode else 'MANUAL'}")

            if should_capture:
                idx = next_idx + saved
                fname = save_dir / f"{class_name}_{idx:04d}.jpg"
                if save_jpeg(processed, fname, quality=jpeg_quality):
                    saved += 1
                    flash_frames = 2
                    print(f"  [{saved:03d}/{count}] Disimpan: {fname.name}")
                else:
                    print(f"  [ERROR] Gagal menyimpan {fname.name}")
    finally:
        cap.release()
        cv2.destroyAllWindows()

    print(f"\n[DONE] {saved} gambar disimpan di {save_dir}")


def capture_from_esp32(class_name: str, count: int, delay: float, ip: str) -> None:
    """Capture gambar langsung dari ESP32-S3 OV5640 via HTTP."""
    capture_url = f"http://{ip}/capture"
    save_dir = SAVE_ROOT / class_name / "raw"
    save_dir.mkdir(parents=True, exist_ok=True)

    next_idx = get_next_index(save_dir, class_name)

    print(f"[INFO] Sumber       : ESP32-S3 ({capture_url})")
    print(f"[INFO] Menyimpan {count} gambar ke: {save_dir}")
    print(f"[INFO] Mulai dari nomor: {next_idx:04d}")
    print("[INFO] Tekan Ctrl+C untuk berhenti.\n")

    saved = 0
    for i in range(count):
        idx = next_idx + i
        try:
            resp = requests.get(capture_url, timeout=5)
            if resp.status_code == 200:
                fname = save_dir / f"{class_name}_{idx:04d}.jpg"
                fname.write_bytes(resp.content)
                saved += 1
                print(f"  [{saved:03d}/{count}] Disimpan: {fname.name}")
            else:
                print(f"  [{idx:04d}] GAGAL: HTTP {resp.status_code}")
        except Exception as e:
            print(f"  [{idx:04d}] ERROR: {e}")
        time.sleep(delay)

    print(f"\n[DONE] {saved} gambar disimpan di {save_dir}")


if __name__ == "__main__":
    valid_classes = load_valid_classes()
    parser = argparse.ArgumentParser(description="Capture dataset makanan (Webcam OV5640-sim / ESP32-S3)")
    parser.add_argument(
        "--class",
        dest="class_name",
        required=True,
        choices=valid_classes,
        help="Nama kelas makanan",
    )
    parser.add_argument(
        "--source",
        choices=["webcam", "esp32"],
        default="webcam",
        help="Sumber kamera: webcam (simulasi OV5640) atau esp32 (HTTP)",
    )
    parser.add_argument("--count", type=int, default=50, help="Jumlah foto yang diambil")
    parser.add_argument("--delay", type=float, default=0.8, help="Jeda antar capture mode auto/esp32 (detik)")
    parser.add_argument("--size", type=int, default=96, help="Resolusi output persegi untuk webcam (default: 96 untuk FOMO)")
    parser.add_argument("--camera", type=int, default=0, help="Index webcam laptop (default: 0)")
    parser.add_argument("--ip", default="192.168.1.42", help="IP ESP32-S3 jika --source esp32")
    parser.add_argument("--jpeg-quality", type=int, default=70, help="Kualitas JPEG 1-100 (default: 70)")
    parser.add_argument("--auto", action="store_true", help="Langsung aktifkan mode auto-capture pada webcam")
    parser.add_argument("--no-sim", action="store_true", help="Nonaktifkan simulasi warna/noise OV5640")

    args = parser.parse_args()

    if args.source == "esp32":
        capture_from_esp32(args.class_name, args.count, args.delay, args.ip)
    else:
        capture_from_webcam(
            class_name=args.class_name,
            count=args.count,
            delay=args.delay,
            size=args.size,
            camera_index=args.camera,
            enable_sim=not args.no_sim,
            auto_mode=args.auto,
            jpeg_quality=args.jpeg_quality,
        )
