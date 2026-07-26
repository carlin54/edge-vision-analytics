#pragma once

#include <string>
#include <vector>
#include <unordered_map>
#include <mutex>

struct SpeedTracker {
    float prev_cx{0};
    float prev_cy{0};
    int64_t prev_ts_ns{0};
    bool initialized{false};
};

struct AnalyticsState {
    std::mutex mutex;
    // Homography matrices per camera (3x3 flattened, row-major)
    std::unordered_map<std::string, std::vector<double>> homography_matrices;
    // Speed tracking per tracker_id
    std::unordered_map<std::string, SpeedTracker> speed_trackers;
};

// Compute speed in km/h using homography
// Returns -1 if speed cannot be computed
float compute_speed(AnalyticsState& state, const std::string& camera_id,
                    const std::string& tracker_id, float cx, float cy, int64_t ts_ns);

// Generate nvdsanalytics config file from per-camera analytics JSON
bool generate_analytics_config(const std::string& output_path,
                               const std::string& config_json);

// AMQP event publishing
struct EventPublisher {
    std::string rmq_host;
    int rmq_port;
    std::string rmq_user;
    std::string rmq_pass;
    void* conn{nullptr}; // amqp_connection_state_t

    bool connect();
    void disconnect();
    bool publish_event(const std::string& json_payload);
};
