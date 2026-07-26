# YOLO training (head detection)

This folder is for model training only (outside runtime services). It uses Ultralytics YOLO for a head detector you can fine-tune on your data or synthetic data.

## Layout
- `data.yaml.example` — point to your train/val/test image folders and classes.
- `requirements.txt` — lightweight deps (Ultralytics + onnx exporter).
- `Makefile` — convenience targets to train and export ONNX.
- `runs/` — created by Ultralytics (ignored if you add .gitignore).

## Quick start
```bash
cd training
python -m venv .venv && source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt

# Copy and edit paths/classes
cp data.yaml.example data.yaml

# Train (override vars as needed)
make train NAME=head-detector EPOCHS=50 BATCH=16 IMG=640

# Export best checkpoint to ONNX
make export NAME=head-detector IMG=640
```

Artifacts:
- Trained weights: `runs/detect/<NAME>/weights/best.pt`
- ONNX export: `runs/detect/<NAME>/weights/best.onnx`

## Move to Triton
Copy the ONNX (or TensorRT engine) to `services/triton/models/<model_name>/1/` and create a matching `config.pbtxt`.

## Synthetic data tips
- Generate scenes with synthetic heads (e.g., Blender/Unreal/simulator) and mix with real frames.
- Keep lighting/pose diversity; include helmets/hats for hard negatives.
- Validate on a small real hold-out set to check domain gap.

