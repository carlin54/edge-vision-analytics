PYTHON ?= python
DATA ?= data/oi4
DATA_GPU ?= data/oi4-full

.PHONY: data data-gpu train train-gpu clip test

data:
	$(PYTHON) download_openimages.py --out $(DATA) --cache data/cache \
		--train-per-class 800 --val-per-class 150 --test-per-class 150

data-gpu:
	$(PYTHON) download_openimages.py --out $(DATA_GPU) --cache data/cache \
		--train-per-class 2500 --val-per-class 150 --test-per-class 150

# CPU-friendly: what the shipped edge model was trained with.
train:
	$(PYTHON) train.py --data $(DATA)/data.yaml --model yolo11n.pt --epochs 30 --imgsz 416 \
		--batch 16 --device cpu --name oi4-yolo11n-416

train-gpu: data-gpu
	$(PYTHON) train.py --data $(DATA_GPU)/data.yaml --model yolo11s.pt --epochs 100 --imgsz 640 \
		--batch 32 --device 0 --workers 8 --patience 20 --name oi4-yolo11s-640

clip:
	curl -sSfo data/test-images.csv https://storage.googleapis.com/openimages/2018_04/test/test-images-with-rotation.csv
	$(PYTHON) make_demo_clip.py --data $(DATA) --meta data/test-images.csv --out ../media

test:
	$(PYTHON) -m pytest -q
