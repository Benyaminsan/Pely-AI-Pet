# FOMO model training artifacts

Run `python scripts/train_model.py` to create the generated-scene FOMO training
artifacts in `models/fomo/`. Run `python scripts/quantize_fomo.py` in the
ESP-PPQ environment to export an ESP32-S3 INT8 `.espdl` and the C header at
`assets/model/fomo_model.h`.

The firmware consumes only the genuine ESP-DL `.espdl` container in the header.
ONNX and PyTorch files are training/export intermediates, not firmware models.
Synthetic-only validation is not evidence of performance on OV5640 captures.
