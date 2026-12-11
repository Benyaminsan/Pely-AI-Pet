"""Evaluate the current FOMO checkpoint on its deterministic synthetic holdout."""
import json
from pathlib import Path
import sys

import torch
from torch.utils.data import DataLoader

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.train_model import (DEFAULT_CONFIDENCE_THRESHOLD, FomoTiny, GeneratedCardScenes,
                                 OUT, read_catalog)


def largest_cluster_size(mask: torch.Tensor) -> int:
    height, width = mask.shape
    seen = set()
    largest = 0
    for y in range(height):
        for x in range(width):
            if not bool(mask[y, x]) or (y, x) in seen:
                continue
            stack = [(y, x)]
            seen.add((y, x))
            size = 0
            while stack:
                cy, cx = stack.pop()
                size += 1
                for ny in range(max(0, cy-1), min(height, cy+2)):
                    for nx in range(max(0, cx-1), min(width, cx+2)):
                        if bool(mask[ny, nx]) and (ny, nx) not in seen:
                            seen.add((ny, nx)); stack.append((ny, nx))
            largest = max(largest, size)
    return largest


def main():
    labels = read_catalog()
    metadata = json.loads((OUT / "training.json").read_text(encoding="utf-8"))
    samples_per_class = int(metadata.get("samples_per_class", 100))
    seed = int(metadata.get("seed", 1234))
    count = samples_per_class * (len(labels) + 1)
    dataset = GeneratedCardScenes(labels, count, seed=seed)
    val_count = min(max(1, count // 10), count - 1)
    train_count = count - val_count
    _, validation = torch.utils.data.random_split(dataset, [train_count, val_count],
        generator=torch.Generator().manual_seed(seed + 1))
    loader = DataLoader(validation, batch_size=24, shuffle=False, num_workers=0)
    model = FomoTiny(len(labels) + 1)
    model.load_state_dict(torch.load(OUT / "fomo_model.pth", map_location="cpu", weights_only=True))
    model.eval()
    threshold = DEFAULT_CONFIDENCE_THRESHOLD
    card_total = card_hits = object_cells = object_cell_hits = 0
    empty_total = empty_false_positives = 0
    cluster2_card_hits = cluster2_empty_fps = 0
    with torch.no_grad():
        for images, target in loader:
            probabilities = model(images)
            confidence, predicted = probabilities.max(dim=-1)
            for i in range(target.shape[0]):
                object_mask = target[i] > 0
                active = (predicted[i] != 0) & (confidence[i] >= threshold)
                if torch.any(object_mask):
                    card_total += 1
                    object_cells += int(object_mask.sum())
                    correct_active = active & (predicted[i] == target[i]) & object_mask
                    object_cell_hits += int(correct_active.sum())
                    card_hits += int(torch.any(correct_active))
                    cluster2_card_hits += int(largest_cluster_size(correct_active) >= 2)
                else:
                    empty_total += 1
                    empty_false_positives += int(torch.any(active))
                    cluster2_empty_fps += int(largest_cluster_size(active) >= 2)
    metrics = {
        "synthetic_only": True,
        "confidence_threshold": threshold,
        "card_detection_recall": round(card_hits / max(1, card_total), 4),
        "card_cell_recall": round(object_cell_hits / max(1, object_cells), 4),
        "empty_frame_false_positive_rate": round(empty_false_positives / max(1, empty_total), 4),
        "min_2_cells_card_detection_recall": round(cluster2_card_hits / max(1, card_total), 4),
        "min_2_cells_empty_frame_false_positive_rate": round(cluster2_empty_fps / max(1, empty_total), 4),
        "validation_cards": card_total,
        "validation_empty_frames": empty_total,
    }
    metadata_path = OUT / "training.json"
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    metadata.pop("validation_metrics", None)
    metadata["deployment_validation"] = metrics
    metadata_path.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
