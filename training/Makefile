PYTHON ?= python
NAME ?= head-detector
EPOCHS ?= 50
BATCH ?= 16
IMG ?= 640
WEIGHTS ?= yolov8m.pt

VENV := .venv
ACT := source $(VENV)/bin/activate

.PHONY: venv train export clean

venv:
	$(PYTHON) -m venv $(VENV)
	$(ACT) && pip install --upgrade pip && pip install -r requirements.txt

train: venv
	$(ACT) && yolo detect train data=data.yaml model=$(WEIGHTS) imgsz=$(IMG) epochs=$(EPOCHS) batch=$(BATCH) name=$(NAME)

export: venv
	$(ACT) && yolo export model=runs/detect/$(NAME)/weights/best.pt format=onnx imgsz=$(IMG)

clean:
	rm -rf $(VENV)

