FROM nvcr.io/nvidia/deepstream:7.1-triton-multiarch AS build

WORKDIR /workspace/deepstream

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential cmake pkg-config \
    libboost-all-dev librabbitmq-dev libcurl4-openssl-dev libjpeg-turbo8-dev \
    libgstreamer-plugins-base1.0-dev libgstrtspserver-1.0-dev \
 && rm -rf /var/lib/apt/lists/*

COPY src/ src/
COPY CMakeLists.txt .

RUN cmake -B build -S . -DCMAKE_BUILD_TYPE=Release && cmake --build build -j$(nproc)

FROM nvcr.io/nvidia/deepstream:7.1-triton-multiarch AS runtime

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    librabbitmq4 libcurl4 libjpeg-turbo8 \
 && rm -rf /var/lib/apt/lists/*

COPY --from=build /workspace/deepstream/build/deepstream_app /app/deepstream_app

ENTRYPOINT ["/app/deepstream_app"]
