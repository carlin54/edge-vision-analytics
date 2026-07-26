#include "analytics.h"
#include "log.h"
#include <amqp.h>
#include <amqp_tcp_socket.h>
#include <boost/json.hpp>
#include <cmath>
#include <cstdio>
#include <fstream>

float compute_speed(AnalyticsState& state, const std::string& camera_id,
                    const std::string& tracker_id, float cx, float cy, int64_t ts_ns) {
    std::lock_guard<std::mutex> lock(state.mutex);

    auto hit = state.homography_matrices.find(camera_id);
    if (hit == state.homography_matrices.end()) return -1.0f;

    const auto& H = hit->second;
    if (H.size() != 9) return -1.0f;

    auto& tracker = state.speed_trackers[tracker_id];
    if (!tracker.initialized) {
        tracker.prev_cx = cx;
        tracker.prev_cy = cy;
        tracker.prev_ts_ns = ts_ns;
        tracker.initialized = true;
        return -1.0f;
    }

    double dt_s = (ts_ns - tracker.prev_ts_ns) / 1.0e9;
    if (dt_s <= 0.0 || dt_s > 5.0) {
        tracker.prev_cx = cx;
        tracker.prev_cy = cy;
        tracker.prev_ts_ns = ts_ns;
        return -1.0f;
    }

    // Apply homography: H * [x, y, 1]^T -> [X, Y, W]^T -> world = [X/W, Y/W]
    auto apply_H = [&H](float px, float py, double& wx, double& wy) {
        double w = H[6] * px + H[7] * py + H[8];
        if (std::abs(w) < 1e-10) { wx = 0; wy = 0; return; }
        wx = (H[0] * px + H[1] * py + H[2]) / w;
        wy = (H[3] * px + H[4] * py + H[5]) / w;
    };

    double wx1, wy1, wx2, wy2;
    apply_H(tracker.prev_cx, tracker.prev_cy, wx1, wy1);
    apply_H(cx, cy, wx2, wy2);

    double dist_m = std::sqrt((wx2 - wx1) * (wx2 - wx1) + (wy2 - wy1) * (wy2 - wy1));
    double speed_ms = dist_m / dt_s;
    double speed_kmh = speed_ms * 3.6;

    tracker.prev_cx = cx;
    tracker.prev_cy = cy;
    tracker.prev_ts_ns = ts_ns;

    if (speed_kmh > 300.0) return -1.0f; // sanity check
    LOG_D("analytics", "Speed computed: camera=%s tracker=%s speed=%.1f km/h",
          camera_id.c_str(), tracker_id.c_str(), speed_kmh);
    return (float)speed_kmh;
}

bool generate_analytics_config(const std::string& output_path, const std::string& config_json) {
    using namespace boost::json;
    error_code ec;
    value v = parse(config_json, ec);
    if (ec) {
        LOG_E("analytics", "Failed to parse analytics config JSON: %s", ec.message().c_str());
        return false;
    }

    if (!v.is_array()) return false;

    std::ofstream out(output_path);
    if (!out.is_open()) return false;

    out << "[property]\n";
    out << "enable=1\n\n";

    // Each array element is a camera config with source_id and analytics array
    array& cameras = v.as_array();
    for (size_t src_idx = 0; src_idx < cameras.size(); src_idx++) {
        if (!cameras[src_idx].is_object()) continue;
        object& cam = cameras[src_idx].as_object();

        if (!cam.contains("analytics") || !cam.at("analytics").is_array()) continue;
        array& analytics = cam.at("analytics").as_array();

        int line_count = 0, roi_count = 0;

        for (auto& rule : analytics) {
            if (!rule.is_object()) continue;
            object& r = rule.as_object();
            std::string type = r.contains("type") ? std::string(r.at("type").as_string()) : "";

            if (type == "line_crossing") {
                line_count++;
                std::string line_id = r.contains("line_id") ? std::string(r.at("line_id").as_string()) : "line-" + std::to_string(line_count);
                std::string direction = r.contains("direction") ? std::string(r.at("direction").as_string()) : "both";

                out << "[line-crossing-stream-" << src_idx << "-" << line_id << "]\n";
                out << "enable=1\n";
                out << "line-crossing-Entry=";
                if (r.contains("points") && r.at("points").is_array()) {
                    auto& pts = r.at("points").as_array();
                    for (size_t i = 0; i < pts.size(); i++) {
                        if (i > 0) out << ";";
                        auto& pt = pts[i].as_array();
                        out << pt[0].as_int64() << ";" << pt[1].as_int64();
                    }
                }
                out << "\n";
                out << "class-id=-1\n";
                if (direction == "both") out << "mode=both\n";
                else out << "mode=" << direction << "\n";
                out << "\n";
            } else if (type == "zone_occupancy") {
                roi_count++;
                std::string zone_id = r.contains("zone_id") ? std::string(r.at("zone_id").as_string()) : "zone-" + std::to_string(roi_count);

                out << "[roi-filtering-stream-" << src_idx << "-" << zone_id << "]\n";
                out << "enable=1\n";
                out << "roi-RF=";
                if (r.contains("polygon") && r.at("polygon").is_array()) {
                    auto& pts = r.at("polygon").as_array();
                    for (size_t i = 0; i < pts.size(); i++) {
                        if (i > 0) out << ";";
                        auto& pt = pts[i].as_array();
                        out << pt[0].as_int64() << ";" << pt[1].as_int64();
                    }
                }
                out << "\n";
                out << "class-id=-1\n";
                out << "inverse-roi=0\n";
                out << "\n";
            }
        }
    }

    out.close();
    LOG_D("analytics", "Generated analytics config: %s (%zu cameras)",
          output_path.c_str(), cameras.size());
    return true;
}

bool EventPublisher::connect() {
    LOG_D("events", "Connecting to RabbitMQ %s:%d", rmq_host.c_str(), rmq_port);
    amqp_connection_state_t c = amqp_new_connection();
    amqp_socket_t* socket = amqp_tcp_socket_new(c);
    if (!socket) {
        LOG_E("events", "Failed to create TCP socket");
        amqp_destroy_connection(c); return false;
    }
    if (amqp_socket_open(socket, rmq_host.c_str(), rmq_port) != AMQP_STATUS_OK) {
        LOG_E("events", "Failed to open socket to %s:%d", rmq_host.c_str(), rmq_port);
        amqp_destroy_connection(c);
        return false;
    }
    amqp_rpc_reply_t login = amqp_login(c, "/", 0, 131072, 5,
                                         AMQP_SASL_METHOD_PLAIN,
                                         rmq_user.c_str(), rmq_pass.c_str());
    if (login.reply_type != AMQP_RESPONSE_NORMAL) {
        LOG_E("events", "Login failed for user=%s", rmq_user.c_str());
        amqp_destroy_connection(c);
        return false;
    }
    amqp_channel_open(c, 1);
    if (amqp_get_rpc_reply(c).reply_type != AMQP_RESPONSE_NORMAL) {
        LOG_E("events", "Channel open failed");
        amqp_connection_close(c, AMQP_REPLY_SUCCESS);
        amqp_destroy_connection(c);
        return false;
    }
    // Declare fanout exchange
    amqp_exchange_declare(c, 1, amqp_cstring_bytes("deepstream.events"),
                          amqp_cstring_bytes("fanout"), 0, 1, 0, 0, amqp_empty_table);
    conn = (void*)c;
    LOG_I("events", "EventPublisher connected to RabbitMQ");
    return true;
}

void EventPublisher::disconnect() {
    if (!conn) return;
    LOG_D("events", "Disconnecting EventPublisher");
    auto c = (amqp_connection_state_t)conn;
    amqp_channel_close(c, 1, AMQP_REPLY_SUCCESS);
    amqp_connection_close(c, AMQP_REPLY_SUCCESS);
    amqp_destroy_connection(c);
    conn = nullptr;
}

bool EventPublisher::publish_event(const std::string& json_payload) {
    if (!conn) {
        if (!connect()) return false;
    }
    auto c = (amqp_connection_state_t)conn;

    LOG_D("events", "Publishing event (%zu bytes)", json_payload.size());

    amqp_bytes_t msg;
    msg.len = json_payload.size();
    msg.bytes = (void*)json_payload.data();

    amqp_basic_properties_t props;
    props._flags = AMQP_BASIC_CONTENT_TYPE_FLAG;
    props.content_type = amqp_cstring_bytes("application/json");

    int rc = amqp_basic_publish(c, 1,
                                amqp_cstring_bytes("deepstream.events"),
                                amqp_cstring_bytes(""), 0, 0, &props, msg);
    if (rc != AMQP_STATUS_OK) {
        LOG_E("events", "Failed to publish event (rc=%d), disconnecting", rc);
        disconnect();
        return false;
    }
    return true;
}
