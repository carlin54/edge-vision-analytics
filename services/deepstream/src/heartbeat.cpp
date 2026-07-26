#include "heartbeat.h"
#include "log.h"
#include <amqp.h>
#include <amqp_tcp_socket.h>
#include <boost/json.hpp>
#include <chrono>
#include <thread>
#include <cstring>
#include <cstdio>

void heartbeat_thread_func(HeartbeatData* data, const std::string& rmq_host, int rmq_port,
                           const std::string& rmq_user, const std::string& rmq_pass,
                           std::atomic<bool>* running) {
    while (running->load(std::memory_order_acquire)) {
        amqp_connection_state_t conn = amqp_new_connection();
        amqp_socket_t* socket = amqp_tcp_socket_new(conn);
        if (!socket) {
            LOG_D("heartbeat", "Failed to create TCP socket, retrying in 5s");
            std::this_thread::sleep_for(std::chrono::seconds(5));
            continue;
        }

        // Set TCP heartbeat to 5s for disconnect detection
        if (amqp_socket_open(socket, rmq_host.c_str(), rmq_port) != AMQP_STATUS_OK) {
            LOG_D("heartbeat", "Failed to open connection to %s:%d, retrying in 5s",
                  rmq_host.c_str(), rmq_port);
            amqp_destroy_connection(conn);
            std::this_thread::sleep_for(std::chrono::seconds(5));
            continue;
        }

        amqp_rpc_reply_t login = amqp_login(conn, "/", 0, 131072, 5,
                                             AMQP_SASL_METHOD_PLAIN,
                                             rmq_user.c_str(), rmq_pass.c_str());
        if (login.reply_type != AMQP_RESPONSE_NORMAL) {
            LOG_D("heartbeat", "Login failed for user=%s, retrying in 5s", rmq_user.c_str());
            amqp_destroy_connection(conn);
            std::this_thread::sleep_for(std::chrono::seconds(5));
            continue;
        }

        amqp_channel_open(conn, 1);
        if (amqp_get_rpc_reply(conn).reply_type != AMQP_RESPONSE_NORMAL) {
            LOG_D("heartbeat", "Channel open failed, retrying in 5s");
            amqp_connection_close(conn, AMQP_REPLY_SUCCESS);
            amqp_destroy_connection(conn);
            std::this_thread::sleep_for(std::chrono::seconds(5));
            continue;
        }

        // Declare fanout exchange
        amqp_exchange_declare(conn, 1, amqp_cstring_bytes("deepstream.heartbeat"),
                              amqp_cstring_bytes("fanout"), 0, 1, 0, 0, amqp_empty_table);
        if (amqp_get_rpc_reply(conn).reply_type != AMQP_RESPONSE_NORMAL) {
            LOG_D("heartbeat", "Exchange declare failed, retrying in 5s");
            amqp_channel_close(conn, 1, AMQP_REPLY_SUCCESS);
            amqp_connection_close(conn, AMQP_REPLY_SUCCESS);
            amqp_destroy_connection(conn);
            std::this_thread::sleep_for(std::chrono::seconds(5));
            continue;
        }

        LOG_I("heartbeat", "Connected to RabbitMQ, publishing every 1s");

        int publish_count = 0;
        while (running->load(std::memory_order_acquire)) {
            boost::json::object payload;
            payload["device_id"] = data->device_id;
            payload["status"] = std::string(data->status);
            payload["fps"] = data->fps.load();
            payload["gpu_util"] = data->gpu_util.load();
            payload["cpu_util"] = data->cpu_util.load();
            payload["mem_used_mb"] = data->mem_used_mb.load();
            payload["dropped_frames"] = (int64_t)data->dropped_frames.load();
            payload["capture_pool_expanded"] = data->capture_pool_expanded.load();
            payload["dropped_captures"] = data->dropped_captures.load();

            {
                std::lock_guard<std::mutex> lock(data->mutex);
                boost::json::array cams;
                for (auto& cam : data->cameras) {
                    boost::json::object c;
                    c["camera_id"] = std::string(cam.camera_id);
                    c["fps"] = cam.fps;
                    c["dropped"] = (int64_t)cam.dropped;
                    c["latency_ms"] = cam.latency_ms;
                    c["status"] = std::string(cam.status);
                    cams.push_back(std::move(c));
                }
                payload["cameras"] = std::move(cams);
            }

            std::string body = boost::json::serialize(payload);
            amqp_bytes_t msg;
            msg.len = body.size();
            msg.bytes = (void*)body.data();

            amqp_basic_properties_t props;
            props._flags = AMQP_BASIC_CONTENT_TYPE_FLAG;
            props.content_type = amqp_cstring_bytes("application/json");

            int rc = amqp_basic_publish(conn, 1,
                                        amqp_cstring_bytes("deepstream.heartbeat"),
                                        amqp_cstring_bytes(""), 0, 0, &props, msg);
            if (rc != AMQP_STATUS_OK) {
                LOG_W("heartbeat", "Publish failed (rc=%d), reconnecting...", rc);
                break;
            }

            publish_count++;
            if (publish_count % 10 == 0) {
                LOG_D("heartbeat", "Published %d heartbeats (status=%s fps=%.1f)",
                      publish_count, data->status, data->fps.load());
            }

            std::this_thread::sleep_for(std::chrono::seconds(1));
        }

        amqp_channel_close(conn, 1, AMQP_REPLY_SUCCESS);
        amqp_connection_close(conn, AMQP_REPLY_SUCCESS);
        amqp_destroy_connection(conn);
    }
}
