#pragma once

#include <atomic>
#include <string>
#include <vector>
#include <mutex>

struct CameraStats {
    char camera_id[64]{};
    float fps{0};
    uint64_t dropped{0};
    float latency_ms{0};
    char status[32]{"streaming"};
};

struct HeartbeatData {
    std::mutex mutex;
    std::string device_id;
    std::atomic<float> fps{0};
    std::atomic<int> gpu_util{0};
    std::atomic<int> cpu_util{0};
    std::atomic<int> mem_used_mb{0};
    std::atomic<uint64_t> dropped_frames{0};
    std::atomic<int> capture_pool_expanded{0};
    std::atomic<int> dropped_captures{0};
    char status[64]{"waiting_for_config"};
    std::vector<CameraStats> cameras;
};

void heartbeat_thread_func(HeartbeatData* data, const std::string& rmq_host, int rmq_port,
                           const std::string& rmq_user, const std::string& rmq_pass,
                           std::atomic<bool>* running);
