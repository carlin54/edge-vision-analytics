# Training: rabbit / car / cat / dog detector

This folder turns public data into the ONNX model the edge node runs. It is
reproducible end to end: the same seed gives the same images and labels, and
every number in the docs comes from a `report.json` written by `train.py`.

```bash
cd training
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt          # GPU: install CUDA torch first

make data                                # ~3.2k train images, ~2 min
make train                               # CPU defaults: yolo11n, 416 px, 30 epochs
make train-gpu                           # GPU: yolo11s, 640 px, 100 epochs, 2.5k images/class
make test                                # unit tests for the dataset code
```

The outputs land in `runs/<name>/`: `weights/best.pt`, `weights/best.onnx`,
`report.json` (val and test metrics, per class, plus CPU latency), and the
Ultralytics plots (`results.png`, `confusion_matrix_normalized.png`, PR
curves).

## Results

The shipped model is `models/eva-yolo11n-416.onnx`, made with `make data && make train`:

* Hardware: 4-vCPU cloud VM, no GPU. Training took 125 min.
* Test split (594 images, never seen): **mAP@50 0.888, mAP@50-95 0.732**, precision 0.880, recall 0.823.
* Per class (mAP@50): rabbit 0.930, dog 0.922, cat 0.911, car 0.790.

Car is weakest because Open Images car photos often contain many small,
distant or partly hidden vehicles. More resolution (`--imgsz 640`) or a
larger model helps most here; that is what the GPU run is for.

![Training curves](../docs/images/training/yolo11n-416-results.png)

![Normalised confusion matrix (validation)](../docs/images/training/yolo11n-416-confusion.png)

Example validation predictions:

![Validation predictions](../docs/images/training/yolo11n-416-val-predictions.jpg)

<!-- GPU-RESULTS -->

## Why these choices

| Decision | Why |
|---|---|
| **Open Images V7**, not COCO | COCO has car, cat and dog but **no rabbit**. Open Images has all four with human-drawn boxes, so one source gives consistent labelling. |
| Official OI splits (train → train, validation → val, test → test) | Test numbers are on images that were never seen or used to choose samples. |
| Images with *group* boxes are dropped | One box around "a crowd of cars" would teach the model that each individual car is background. |
| *Depictions* are dropped by default | Cartoons, toys and Easter-bunny drawings are common for "rabbit" and don't look like CCTV footage. Pass `--allow-depictions` to keep them. |
| Per-class quotas, rarest class filled first | Stops cars from swamping the set. An image with a cat *and* a dog counts toward both. |
| **YOLO11n at 416 px** for the shipped model | It runs at real-time-ish rates on a CPU with ONNX Runtime and fits Jetson-class devices. The GPU run (YOLO11s at 640 px) is the accuracy reference. |
| Fine-tune from COCO weights | COCO already knows cars, cats and dogs, so only rabbits are new. That is the main reason the model is usable after a short run. |

## Files

| File | Purpose |
|---|---|
| `download_openimages.py` | Streams the OI bbox CSVs, filtered on the fly (the train CSV is 2.2 GB). Samples images per class, downloads them from the public S3 bucket, downscales them to 640 px and writes YOLO labels, `data.yaml` and `dataset_card.json`. |
| `evapipe/openimages.py` | The pure, tested part: CSV filtering, eligibility, sampling and YOLO conversion. |
| `train.py` | Fine-tune, then evaluate on val **and** test, export ONNX, benchmark CPU latency and write `report.json`. |
| `make_demo_clip.py` | Builds `media/demo.mp4` from test-split photos, with attribution. |
| `prepare_dataset.py` | The older manifest-based splitter, used for frames captured from your own cameras. |

## Improving the model for your cameras

Open Images is mostly daylight, eye-level photography. Security cameras are
often high-angle, low-resolution and infrared at night. The platform has the
pieces to close that gap:

1. Turn on capture for a device (**Devices** page). Low-confidence tracks are
   saved as frames under **Captures**.
2. Route captures into a dataset (**Datasets & Annotation**) and correct the
   boxes.
3. Add that dataset's export to `data.yaml` and fine-tune from your current
   `best.pt` for 20 to 30 epochs.

## Licences

* Open Images annotations: © Google LLC, CC BY 4.0.
* Open Images images: each image keeps its own Flickr licence (listed as
  CC BY 2.0). Downloaded images are **not** committed to this repo. The demo
  clip's photos are credited individually in `media/ATTRIBUTION.md`.
* YOLO11 base weights and the Ultralytics library: AGPL-3.0. Models
  fine-tuned from them carry that licence. Keep that in mind before shipping
  this in a closed product.
