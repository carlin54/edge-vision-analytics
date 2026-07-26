# Triton model server

Use this as the model repo host for DeepStream (`nvinferserver`).

## Layout
- Place models under `services/triton/models/<model_name>/`.
- Each model folder needs:
  - `config.pbtxt`
  - one or more versions: `1/model.plan` (TensorRT), or `1/model.onnx`.

## YOLO starting points
- Train your YOLO (v5/8/etc.), export to ONNX.
- Build a TensorRT engine (optional) or let Triton load ONNX directly (slower first load).
- Sample `config.pbtxt` references:
  - NVIDIA Triton YOLO examples: see DeepStream sample `config_infer_server_primary_yoloV8.txt` for tensor dims/postproc expectations.
  - Triton docs: https://github.com/triton-inference-server/server/tree/main/docs

### Minimal `config.pbtxt` skeleton (edit for your shapes/classes)
```
name: "yolov8"
platform: "tensorrt_plan"  # or "onnxruntime_onnx"
max_batch_size: 4
input [
  { name: "images" data_type: TYPE_FP32 dims: [3, 640, 640] }
]
output [
  { name: "output0" data_type: TYPE_FP32 dims: [84, 8400] }
]
instance_group [{ kind: KIND_GPU }]
dynamic_batching { preferred_batch_size: [1,2,4] max_queue_delay_microseconds: 2000 }
```

Adjust for your export (dims/names differ by YOLO variant and exporter). Make sure the DeepStream YOLO parser matches the output format.

## Health checks
- HTTP: `http://triton:8000/v2/health/ready`
- gRPC: `triton:8001`

## Dev loop
1) Put your model under `services/triton/models/...`.
2) `docker compose up triton`.
3) From DeepStream, point `nvinferserver` to `triton:8001` and set `infer_config` to your model name.

