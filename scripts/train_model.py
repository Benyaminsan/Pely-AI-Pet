"""Train the project's small FOMO-style heatmap detector (no YOLO dependency).

The model is trained from the exact printable/display cards in data/sample_cards.
The script exports ONNX only. Convert that ONNX to ESP-DL with
scripts/quantize_fomo.py after reviewing the validation report.

Usage: python scripts/train_model.py --epochs 30 --samples-per-class 300
"""
from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter
import torch
from torch import nn
from torch.utils.data import Dataset, DataLoader

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "data" / "food_catalog.json"
CARDS = ROOT / "data" / "sample_cards"
OUT = ROOT / "models" / "fomo"
WIDTH = HEIGHT = 96
GRID = 12
DEFAULT_CONFIDENCE_THRESHOLD = 0.30


def read_catalog():
    foods = json.loads(CATALOG.read_text(encoding="utf-8"))["foods"]
    labels = [str(food["id"]) for food in foods]
    missing = [label for label in labels if not (CARDS / f"{label}.png").is_file()]
    if missing:
        raise FileNotFoundError(f"Missing generated card images: {', '.join(missing)}")
    return labels


class GeneratedCardScenes(Dataset):
    """Procedurally render camera-like scenes from the project's actual card PNGs."""
    def __init__(self, labels: list[str], count: int, seed: int):
        self.labels, self.count, self.seed = labels, count, seed
        self.cards = [Image.open(CARDS / f"{label}.png").convert("RGB") for label in labels]

    def __len__(self):
        return self.count

    def __getitem__(self, index):
        rng = random.Random(self.seed + index)
        # 240x240 matches the firmware's default center-crop from QVGA 320x240.
        w = h = 240
        color = tuple(rng.randint(35, 220) for _ in range(3))
        img = Image.new("RGB", (w, h), color)
        draw = ImageDraw.Draw(img)
        # A few desk/room-like planes and soft texture keep background negatives varied.
        for _ in range(rng.randint(3, 8)):
            x0, y0 = rng.randrange(w), rng.randrange(h)
            x1 = min(w, x0 + rng.randrange(20, 150)); y1 = min(h, y0 + rng.randrange(10, 100))
            shade = tuple(max(0, min(255, c + rng.randint(-35, 35))) for c in color)
            draw.rectangle((x0, y0, x1, y1), fill=shade)

        has_card = rng.random() >= 0.25
        target_class, card_mask = 0, None  # channel 0 is background
        if has_card:
            class_id = rng.randrange(len(self.labels))
            card = self.cards[class_id]
            ch = rng.randint(70, 220)
            cw = max(24, int(ch * card.width / card.height))
            card = card.resize((cw, ch), Image.Resampling.LANCZOS)
            card = ImageEnhance.Brightness(card).enhance(rng.uniform(0.65, 1.25))
            card = ImageEnhance.Color(card).enhance(rng.uniform(0.65, 1.35))
            angle = rng.uniform(-28, 28)
            card = card.rotate(angle, expand=True, fillcolor=color,
                               resample=Image.Resampling.BICUBIC)
            card_mask = Image.new("L", (cw, ch), 255).rotate(angle, expand=True, fillcolor=0,
                                resample=Image.Resampling.NEAREST)
            x = rng.randint(-card.width // 3, max(-card.width // 3, w - card.width // 2))
            y = rng.randint(-card.height // 3, max(-card.height // 3, h - card.height // 2))
            # Ensure part of the food card stays in the camera frame.
            x = min(w - 4, max(4 - card.width, x)); y = min(h - 4, max(4 - card.height, y))
            img.paste(card, (x, y), card_mask)
            # Simulated screen glare and partial finger occlusion.
            if rng.random() < 0.35:
                overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
                od = ImageDraw.Draw(overlay)
                gx, gy = x + rng.randrange(max(1, cw)), y + rng.randrange(max(1, ch))
                od.ellipse((gx-18, gy-8, gx+30, gy+12), fill=(255, 255, 255, rng.randrange(25, 90)))
                img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
            if rng.random() < 0.22:
                d = ImageDraw.Draw(img)
                ox, oy = x + rng.randrange(max(1, cw)), y + rng.randrange(max(1, ch))
                d.ellipse((ox-9, oy-5, ox+25, oy+22), fill=(190, 133, 105))
            target_class = class_id + 1

        if rng.random() < 0.4:
            img = img.filter(ImageFilter.GaussianBlur(rng.uniform(0.1, 1.2)))
        img = img.resize((WIDTH, HEIGHT), Image.Resampling.BILINEAR)
        arr = np.asarray(img, dtype=np.float32) / 255.0
        target = np.zeros((GRID, GRID), dtype=np.int64)
        if card_mask is not None:
            small_mask = card_mask.resize((WIDTH, HEIGHT), Image.Resampling.NEAREST)
            for gy in range(GRID):
                py = min(HEIGHT - 1, int((gy + 0.5) * HEIGHT / GRID))
                for gx in range(GRID):
                    px = min(WIDTH - 1, int((gx + 0.5) * WIDTH / GRID))
                    if small_mask.getpixel((px, py)):
                        target[gy, gx] = target_class
        return torch.from_numpy(arr), torch.from_numpy(target)


class FomoTiny(nn.Module):
    """Small stride-8 FOMO heatmap model; output is NHWC probabilities."""
    def __init__(self, classes: int):
        super().__init__()
        self.features = nn.Sequential(
            nn.Conv2d(3, 16, 3, stride=2, padding=1, bias=False), nn.BatchNorm2d(16), nn.ReLU(inplace=True),
            nn.Conv2d(16, 24, 3, stride=2, padding=1, bias=False), nn.BatchNorm2d(24), nn.ReLU(inplace=True),
            nn.Conv2d(24, 32, 3, stride=2, padding=1, bias=False), nn.BatchNorm2d(32), nn.ReLU(inplace=True),
            nn.Conv2d(32, 32, 3, padding=1, bias=False), nn.BatchNorm2d(32), nn.ReLU(inplace=True),
            nn.Conv2d(32, classes, 1),
        )

    def forward(self, images):
        # External contract is NHWC [1,96,96,3], as required by vision_ai.
        logits = self.features(images.permute(0, 3, 1, 2).contiguous())
        return torch.softmax(logits, dim=1).permute(0, 2, 3, 1).contiguous()


def main():
    parser = argparse.ArgumentParser(description="Train a card-specific FOMO heatmap model")
    parser.add_argument("--epochs", type=int, default=30)
    parser.add_argument("--samples-per-class", type=int, default=300)
    parser.add_argument("--seed", type=int, default=1234)
    parser.add_argument("--device", default="cuda" if torch.cuda.is_available() else "cpu")
    args = parser.parse_args()
    if args.epochs < 1 or args.samples_per_class < 10:
        parser.error("epochs must be positive and samples-per-class at least 10")
    random.seed(args.seed); np.random.seed(args.seed); torch.manual_seed(args.seed)
    labels = read_catalog()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "labels.json").write_text(json.dumps({"background": 0, "food_ids": labels,
        "input": [1, HEIGHT, WIDTH, 3], "layout": "NHWC", "normalization": "rgb_0_1",
        "output": [1, GRID, GRID, len(labels) + 1], "output_mode": "softmax_probabilities"},
        indent=2) + "\n", encoding="utf-8")

    dataset = GeneratedCardScenes(labels, args.samples_per_class * (len(labels) + 1), args.seed)
    val_count = min(max(1, len(dataset) // 10), len(dataset) - 1)
    train_count = len(dataset) - val_count
    train_ds, val_ds = torch.utils.data.random_split(dataset, [train_count, val_count],
        generator=torch.Generator().manual_seed(args.seed + 1))
    loader = DataLoader(train_ds, batch_size=24, shuffle=True, num_workers=0)
    val_loader = DataLoader(val_ds, batch_size=24, shuffle=False, num_workers=0)
    model = FomoTiny(len(labels) + 1).to(args.device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=1e-3, weight_decay=1e-4)
    # Balance the small card mask against background cells while retaining hard negatives.
    weights = torch.tensor([0.05] + [1.0] * len(labels), device=args.device)
    for epoch in range(args.epochs):
        model.train(); train_loss = 0.0
        for images, target in loader:
            images, target = images.to(args.device), target.to(args.device)
            probs = model(images)
            log_probs = torch.log(probs.clamp_min(1e-7)).permute(0, 3, 1, 2).contiguous()
            loss = nn.functional.nll_loss(log_probs, target, weight=weights)
            optimizer.zero_grad(); loss.backward(); optimizer.step(); train_loss += loss.item()
        model.eval(); positive_correct = positive_total = detected_scenes = positive_scenes = 0
        background_correct = background_total = empty_frame_false_positives = negative_scenes = 0
        with torch.no_grad():
            for images, target in val_loader:
                probs = model(images.to(args.device)).cpu()
                confidence, pred = probs.max(dim=-1)
                for i in range(target.shape[0]):
                    object_cells = target[i] > 0
                    background_cells = ~object_cells
                    background_total += int(background_cells.sum())
                    background_correct += int((pred[i][background_cells] == 0).sum())
                    if torch.any(object_cells):
                        positive_scenes += 1
                        positive_total += int(object_cells.sum())
                        active_correct = (pred[i] == target[i]) & (confidence[i] >= DEFAULT_CONFIDENCE_THRESHOLD) & object_cells
                        positive_correct += int(active_correct.sum())
                        food_class = int(target[i][object_cells][0])
                        detected_scenes += int(torch.any((pred[i] == food_class) &
                            (confidence[i] >= DEFAULT_CONFIDENCE_THRESHOLD) & object_cells))
                    else:
                        negative_scenes += 1
                        empty_frame_false_positives += int(torch.any(
                            (pred[i] != 0) & (confidence[i] >= DEFAULT_CONFIDENCE_THRESHOLD)))
        cell_recall = positive_correct / max(1, positive_total)
        scene_recall = detected_scenes / max(1, positive_scenes)
        background_recall = background_correct / max(1, background_total)
        empty_frame_fpr = empty_frame_false_positives / max(1, negative_scenes)
        print(f"epoch {epoch+1}/{args.epochs} loss={train_loss/max(1,len(loader)):.4f} "
              f"card_cell_recall={cell_recall:.3f} card_detect_recall={scene_recall:.3f} "
              f"background_cell_recall={background_recall:.3f} empty_frame_fpr={empty_frame_fpr:.3f}")

    model.cpu().eval()
    torch.onnx.export(model, torch.zeros(1, HEIGHT, WIDTH, 3), OUT / "fomo_model.onnx",
        input_names=["image"], output_names=["heatmap"], opset_version=13,
        dynamic_axes=None, do_constant_folding=True, dynamo=False)
    (OUT / "training.json").write_text(json.dumps({"architecture": "FOMO-Tiny-stride8", "labels": labels,
        "background_channel": 0, "input": [1, HEIGHT, WIDTH, 3], "output": [1, GRID, GRID, len(labels)+1],
        "normalization": "RGB / 255", "synthetic_only": True, "epochs": args.epochs,
        "samples_per_class": args.samples_per_class, "seed": args.seed,
        "confidence_threshold": DEFAULT_CONFIDENCE_THRESHOLD,
        "note": "Cell accuracy on generated scenes is not a real-camera accuracy estimate."}, indent=2) + "\n", encoding="utf-8")
    torch.save(model.state_dict(), OUT / "fomo_model.pth")
    metrics = {"card_cell_recall": round(cell_recall, 4), "card_detect_recall": round(scene_recall, 4),
               "background_cell_recall": round(background_recall, 4),
               "empty_frame_false_positive_rate": round(empty_frame_fpr, 4)}
    training_metadata = json.loads((OUT / "training.json").read_text(encoding="utf-8"))
    training_metadata["validation_metrics"] = metrics
    (OUT / "training.json").write_text(json.dumps(training_metadata, indent=2) + "\n", encoding="utf-8")
    print(f"ONNX exported to {OUT / 'fomo_model.onnx'}; quantize with scripts/quantize_fomo.py")


if __name__ == "__main__":
    main()
