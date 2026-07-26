FROM ultralytics/ultralytics:latest

WORKDIR /workspace

RUN pip install --no-cache-dir requests

COPY train.py .

ENTRYPOINT ["python", "train.py"]
