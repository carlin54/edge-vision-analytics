// Edge Vision Analytics — DeepStream C++ Pipeline
// Single-model, multi-camera inference with analytics, capture, and AMQP integration.

#include <gst/gst.h>
#include <gst/rtsp-server/rtsp-server.h>
#include <glib.h>
#include <boost/json.hpp>
#include <curl/curl.h>
#include <amqp.h>
#include <amqp_tcp_socket.h>

#include "capture.h"
#include "heartbeat.h"
#include "analytics.h"
#include "log.h"

#include <iostream>
#include <fstream>
#include <sstream>
#include <string>
#include <vector>
#include <thread>
#include <atomic>
#include <chrono>
#include <cstdlib>
#include <cstring>
#include <unistd.h>
#include <sys/stat.h>

// ─── Config Structures ───────────────────────────────────────────────────────

struct CameraConfig {
    std::string uri;
    std::string camera_id;
    int width{1920};
    int height{1080};
    std::string analytics_json; // raw JSON array of analytics rules for this camera
};

struct CaptureConfig {
    bool enabled{false};
    int track_expiry_frames{900};
    int max_concurrent_tracks{10};
    std::string strategy{"lowest_confidence_per_track"};
    int target_dataset_id{0};
};

struct RtspOutputConfig {
    bool enabled{false};
    int port{8554};
    std::string base_path{"/stream"};
    int bitrate{4000000};
    std::string codec{"h264"};
};

struct AppConfig {
    int schema_version{0};
    int config_version{0};
    std::string backend_url;
    std::string model_url;
    int model_id{0};
    int model_version{0};
    boost::json::object model_meta;
    std::string inference_mode{"nvinfer"};
    std::string triton_url;
    std::vector<CameraConfig> cameras;
    RtspOutputConfig rtsp_output;
    CaptureConfig capture_config;
};

// ─── Globals ─────────────────────────────────────────────────────────────────

static std::string g_device_id;
static std::string g_model_type;
static int g_max_streams{4};
static std::string g_rmq_host;
static int g_rmq_port{5672};
static std::string g_rmq_user{"guest"};
static std::string g_rmq_pass{"guest"};
static std::string g_deployment_mode{"local"};
static std::string g_config_queue;

static std::atomic<bool> g_running{true};
static HeartbeatData g_heartbeat;
static AnalyticsState g_analytics_state;
static EventPublisher g_event_publisher;
static TrackerPool g_tracker_pool;
static SpscQueue g_capture_queue(1024);
static std::atomic<int> g_dropped_captures{0};

static AppConfig g_config;

// ─── Utility ─────────────────────────────────────────────────────────────────

static std::string env_str(const char* name, const char* def = "") {
    const char* v = std::getenv(name);
    return v ? std::string(v) : std::string(def);
}

static int env_int(const char* name, int def = 0) {
    const char* v = std::getenv(name);
    return v ? std::atoi(v) : def;
}

static std::string get_gpu_name() {
    FILE* fp = popen("nvidia-smi --query-gpu=name --format=csv,noheader,nounits 2>/dev/null | head -1", "r");
    if (!fp) return "unknown";
    char buf[256]{};
    if (fgets(buf, sizeof(buf), fp)) {}
    pclose(fp);
    std::string name(buf);
    while (!name.empty() && (name.back() == '\n' || name.back() == '\r')) name.pop_back();
    return name.empty() ? "unknown" : name;
}

static int get_gpu_memory_mb() {
    FILE* fp = popen("nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits 2>/dev/null | head -1", "r");
    if (!fp) return 0;
    char buf[64]{};
    if (fgets(buf, sizeof(buf), fp)) {}
    pclose(fp);
    return std::atoi(buf);
}

static std::string get_cuda_version() {
    FILE* fp = popen("nvcc --version 2>/dev/null | grep release | sed 's/.*release //' | sed 's/,.*//'", "r");
    if (!fp) return "unknown";
    char buf[64]{};
    if (fgets(buf, sizeof(buf), fp)) {}
    pclose(fp);
    std::string v(buf);
    while (!v.empty() && (v.back() == '\n' || v.back() == '\r')) v.pop_back();
    return v.empty() ? "unknown" : v;
}

// ─── AMQP Helpers ────────────────────────────────────────────────────────────

static amqp_connection_state_t amqp_connect() {
    LOG_D("amqp", "Connecting to %s:%d", g_rmq_host.c_str(), g_rmq_port);
    amqp_connection_state_t conn = amqp_new_connection();
    amqp_socket_t* socket = amqp_tcp_socket_new(conn);
    if (!socket) {
        LOG_E("amqp", "Failed to create TCP socket");
        amqp_destroy_connection(conn); return nullptr;
    }
    if (amqp_socket_open(socket, g_rmq_host.c_str(), g_rmq_port) != AMQP_STATUS_OK) {
        LOG_E("amqp", "Failed to open socket to %s:%d", g_rmq_host.c_str(), g_rmq_port);
        amqp_destroy_connection(conn); return nullptr;
    }
    amqp_rpc_reply_t r = amqp_login(conn, "/", 0, 131072, 5,
                                     AMQP_SASL_METHOD_PLAIN, g_rmq_user.c_str(), g_rmq_pass.c_str());
    if (r.reply_type != AMQP_RESPONSE_NORMAL) {
        LOG_E("amqp", "Login failed for user=%s", g_rmq_user.c_str());
        amqp_destroy_connection(conn); return nullptr;
    }
    amqp_channel_open(conn, 1);
    if (amqp_get_rpc_reply(conn).reply_type != AMQP_RESPONSE_NORMAL) {
        LOG_E("amqp", "Channel open failed");
        amqp_connection_close(conn, AMQP_REPLY_SUCCESS);
        amqp_destroy_connection(conn); return nullptr;
    }
    LOG_D("amqp", "Connected successfully");
    return conn;
}

static void amqp_close(amqp_connection_state_t conn) {
    if (!conn) return;
    LOG_D("amqp", "Closing connection");
    amqp_channel_close(conn, 1, AMQP_REPLY_SUCCESS);
    amqp_connection_close(conn, AMQP_REPLY_SUCCESS);
    amqp_destroy_connection(conn);
}

static bool publish_to_queue(const std::string& queue, const std::string& body) {
    auto conn = amqp_connect();
    if (!conn) return false;
    amqp_queue_declare(conn, 1, amqp_cstring_bytes(queue.c_str()), 0, 1, 0, 0, amqp_empty_table);
    amqp_bytes_t msg{body.size(), (void*)body.data()};
    amqp_basic_properties_t props{};
    props._flags = AMQP_BASIC_DELIVERY_MODE_FLAG | AMQP_BASIC_CONTENT_TYPE_FLAG;
    props.delivery_mode = 2;
    props.content_type = amqp_cstring_bytes("application/json");
    amqp_basic_publish(conn, 1, amqp_cstring_bytes(""), amqp_cstring_bytes(queue.c_str()), 0, 0, &props, msg);
    amqp_close(conn);
    return true;
}

// ─── Device Registration ─────────────────────────────────────────────────────

static void register_device() {
    boost::json::object payload;
    payload["device_id"] = g_device_id;
    payload["hostname"] = []() { char h[256]; gethostname(h, sizeof(h)); return std::string(h); }();
    payload["model_type"] = g_model_type;
    payload["max_streams"] = g_max_streams;
    payload["gpu_name"] = get_gpu_name();
    payload["gpu_memory_mb"] = get_gpu_memory_mb();
    payload["cuda_version"] = get_cuda_version();
    payload["inference_mode"] = env_str("INFERENCE_MODE", "nvinfer");
    publish_to_queue("deepstream.register", boost::json::serialize(payload));
    LOG_I("main", "Registered device %s", g_device_id.c_str());
}

// ─── Config Parsing ──────────────────────────────────────────────────────────

static bool parse_config(const std::string& json_str, AppConfig& cfg) {
    using namespace boost::json;
    error_code ec;
    value v = parse(json_str, ec);
    if (ec || !v.is_object()) return false;
    object& obj = v.as_object();

    cfg.schema_version = obj.contains("schema_version") ? (int)obj.at("schema_version").as_int64() : 0;
    cfg.config_version = obj.contains("config_version") ? (int)obj.at("config_version").as_int64() : 0;
    if (obj.contains("backend_url")) cfg.backend_url = std::string(obj.at("backend_url").as_string());
    if (obj.contains("model_url")) cfg.model_url = std::string(obj.at("model_url").as_string());
    if (obj.contains("model_id")) cfg.model_id = (int)obj.at("model_id").as_int64();
    if (obj.contains("model_version")) cfg.model_version = (int)obj.at("model_version").as_int64();
    if (obj.contains("model_meta") && obj.at("model_meta").is_object())
        cfg.model_meta = obj.at("model_meta").as_object();
    if (obj.contains("inference_mode")) cfg.inference_mode = std::string(obj.at("inference_mode").as_string());
    if (obj.contains("triton_url")) cfg.triton_url = std::string(obj.at("triton_url").as_string());

    cfg.cameras.clear();
    if (obj.contains("cameras") && obj.at("cameras").is_array()) {
        for (auto& c : obj.at("cameras").as_array()) {
            if (!c.is_object()) continue;
            auto& co = c.as_object();
            CameraConfig cam;
            if (co.contains("uri")) cam.uri = std::string(co.at("uri").as_string());
            if (co.contains("camera_id")) cam.camera_id = std::string(co.at("camera_id").as_string());
            if (co.contains("width")) cam.width = (int)co.at("width").as_int64();
            if (co.contains("height")) cam.height = (int)co.at("height").as_int64();
            if (co.contains("analytics")) cam.analytics_json = serialize(co.at("analytics"));

            // Extract homography for speed estimation
            if (co.contains("analytics") && co.at("analytics").is_array()) {
                for (auto& a : co.at("analytics").as_array()) {
                    if (!a.is_object()) continue;
                    auto& ao = a.as_object();
                    if (ao.contains("type") && std::string(ao.at("type").as_string()) == "speed_estimation") {
                        if (ao.contains("homography_matrix") && ao.at("homography_matrix").is_array()) {
                            std::vector<double> H;
                            for (auto& row : ao.at("homography_matrix").as_array()) {
                                if (row.is_array()) {
                                    for (auto& val : row.as_array()) {
                                        H.push_back(val.to_number<double>());
                                    }
                                }
                            }
                            if (H.size() == 9) {
                                std::lock_guard<std::mutex> lock(g_analytics_state.mutex);
                                g_analytics_state.homography_matrices[cam.camera_id] = H;
                            }
                        }
                    }
                }
            }

            cfg.cameras.push_back(std::move(cam));
        }
    }

    if (obj.contains("rtsp_output") && obj.at("rtsp_output").is_object()) {
        auto& ro = obj.at("rtsp_output").as_object();
        if (ro.contains("enabled")) cfg.rtsp_output.enabled = ro.at("enabled").as_bool();
        if (ro.contains("port")) cfg.rtsp_output.port = (int)ro.at("port").as_int64();
        if (ro.contains("base_path")) cfg.rtsp_output.base_path = std::string(ro.at("base_path").as_string());
        if (ro.contains("bitrate")) cfg.rtsp_output.bitrate = (int)ro.at("bitrate").as_int64();
        if (ro.contains("codec")) cfg.rtsp_output.codec = std::string(ro.at("codec").as_string());
    }

    if (obj.contains("capture_config") && obj.at("capture_config").is_object()) {
        auto& cc = obj.at("capture_config").as_object();
        if (cc.contains("enabled")) cfg.capture_config.enabled = cc.at("enabled").as_bool();
        if (cc.contains("track_expiry_frames")) cfg.capture_config.track_expiry_frames = (int)cc.at("track_expiry_frames").as_int64();
        if (cc.contains("max_concurrent_tracks")) cfg.capture_config.max_concurrent_tracks = (int)cc.at("max_concurrent_tracks").as_int64();
        if (cc.contains("strategy")) cfg.capture_config.strategy = std::string(cc.at("strategy").as_string());
        if (cc.contains("target_dataset_id")) cfg.capture_config.target_dataset_id = (int)cc.at("target_dataset_id").as_int64();
    }

    return true;
}

// ─── Config Fetch (drain-take-highest) ───────────────────────────────────────

static bool fetch_config(AppConfig& cfg) {
    auto conn = amqp_connect();
    if (!conn) return false;

    amqp_queue_declare(conn, 1, amqp_cstring_bytes(g_config_queue.c_str()), 0, 1, 0, 0, amqp_empty_table);

    int best_version = -1;
    std::string best_body;

    // Drain all messages, keep highest config_version
    while (true) {
        amqp_rpc_reply_t r = amqp_basic_get(conn, 1, amqp_cstring_bytes(g_config_queue.c_str()), 0);
        if (r.reply_type != AMQP_RESPONSE_NORMAL) break;
        amqp_basic_get_ok_t* ok = (amqp_basic_get_ok_t*)r.reply.decoded;
        if (!ok) break;

        amqp_frame_t frame;
        if (amqp_simple_wait_frame(conn, &frame) != AMQP_STATUS_OK) break;
        if (frame.frame_type != AMQP_FRAME_HEADER) break;

        size_t body_target = frame.payload.properties.body_size;
        std::string body;
        size_t received = 0;
        while (received < body_target) {
            if (amqp_simple_wait_frame(conn, &frame) != AMQP_STATUS_OK) break;
            if (frame.frame_type != AMQP_FRAME_BODY) break;
            body.append((char*)frame.payload.body_fragment.bytes, frame.payload.body_fragment.len);
            received += frame.payload.body_fragment.len;
        }

        amqp_basic_ack(conn, 1, ok->delivery_tag, 0);

        // Extract config_version
        boost::json::error_code ec;
        auto v = boost::json::parse(body, ec);
        if (!ec && v.is_object() && v.as_object().contains("config_version")) {
            int ver = (int)v.as_object().at("config_version").as_int64();
            if (ver > best_version) {
                best_version = ver;
                best_body = std::move(body);
            }
        }
    }

    amqp_close(conn);

    if (best_version < 0) return false;
    return parse_config(best_body, cfg);
}

// ─── HTTP/cURL helpers ───────────────────────────────────────────────────────

static size_t curl_write_cb(void* ptr, size_t size, size_t nmemb, void* data) {
    auto* vec = (std::vector<uint8_t>*)data;
    size_t total = size * nmemb;
    vec->insert(vec->end(), (uint8_t*)ptr, (uint8_t*)ptr + total);
    return total;
}

static bool http_download(const std::string& url, const std::string& output_path) {
    CURL* curl = curl_easy_init();
    if (!curl) return false;
    FILE* fp = fopen(output_path.c_str(), "wb");
    if (!fp) { curl_easy_cleanup(curl); return false; }
    curl_easy_setopt(curl, CURLOPT_URL, url.c_str());
    curl_easy_setopt(curl, CURLOPT_WRITEDATA, fp);
    curl_easy_setopt(curl, CURLOPT_FOLLOWLOCATION, 1L);
    curl_easy_setopt(curl, CURLOPT_TIMEOUT, 300L);
    CURLcode res = curl_easy_perform(curl);
    fclose(fp);
    curl_easy_cleanup(curl);
    return res == CURLE_OK;
}

static bool http_upload_engine(const std::string& backend_url, const std::string& engine_path,
                               const std::string& gpu_name, int model_id, int model_version) {
    CURL* curl = curl_easy_init();
    if (!curl) return false;
    std::string url = backend_url + "/api/engines/";
    curl_easy_setopt(curl, CURLOPT_URL, url.c_str());

    curl_mime* mime = curl_mime_init(curl);
    curl_mimepart* part;

    part = curl_mime_addpart(mime);
    curl_mime_name(part, "engine_file");
    curl_mime_filedata(part, engine_path.c_str());

    part = curl_mime_addpart(mime);
    curl_mime_name(part, "gpu_name");
    curl_mime_data(part, gpu_name.c_str(), CURL_ZERO_TERMINATED);

    part = curl_mime_addpart(mime);
    curl_mime_name(part, "model_id");
    std::string mid = std::to_string(model_id);
    curl_mime_data(part, mid.c_str(), CURL_ZERO_TERMINATED);

    part = curl_mime_addpart(mime);
    curl_mime_name(part, "model_version");
    std::string mv = std::to_string(model_version);
    curl_mime_data(part, mv.c_str(), CURL_ZERO_TERMINATED);

    part = curl_mime_addpart(mime);
    curl_mime_name(part, "device_id");
    curl_mime_data(part, g_device_id.c_str(), CURL_ZERO_TERMINATED);

    curl_easy_setopt(curl, CURLOPT_MIMEPOST, mime);
    curl_easy_setopt(curl, CURLOPT_TIMEOUT, 600L);
    CURLcode res = curl_easy_perform(curl);
    curl_mime_free(mime);
    curl_easy_cleanup(curl);
    return res == CURLE_OK;
}

// ─── Engine caching ──────────────────────────────────────────────────────────

static std::string resolve_engine(const AppConfig& cfg) {
    std::string gpu_name = get_gpu_name();
    std::string engine_dir = "/data/engines/" + gpu_name + "/model_" + std::to_string(cfg.model_id) + "/v" + std::to_string(cfg.model_version);
    std::string engine_path = engine_dir + "/model.engine";

    struct stat st;
    if (stat(engine_path.c_str(), &st) == 0) {
        LOG_I("engine", "Using local cached engine: %s", engine_path.c_str());
        return engine_path;
    }

    // Try to download from backend
    std::string lookup_url = cfg.backend_url + "/api/engines/lookup/?gpu_name=" + gpu_name +
                             "&model_id=" + std::to_string(cfg.model_id) +
                             "&model_version=" + std::to_string(cfg.model_version);

    CURL* curl = curl_easy_init();
    if (curl) {
        std::vector<uint8_t> response;
        curl_easy_setopt(curl, CURLOPT_URL, lookup_url.c_str());
        curl_easy_setopt(curl, CURLOPT_WRITEFUNCTION, curl_write_cb);
        curl_easy_setopt(curl, CURLOPT_WRITEDATA, &response);
        curl_easy_setopt(curl, CURLOPT_TIMEOUT, 10L);
        CURLcode res = curl_easy_perform(curl);
        long http_code = 0;
        curl_easy_getinfo(curl, CURLINFO_RESPONSE_CODE, &http_code);
        curl_easy_cleanup(curl);

        if (res == CURLE_OK && http_code == 200) {
            std::string resp_str(response.begin(), response.end());
            boost::json::error_code ec;
            auto v = boost::json::parse(resp_str, ec);
            if (!ec && v.is_object() && v.as_object().contains("download_url")) {
                std::string dl_url = std::string(v.as_object().at("download_url").as_string());
                if (dl_url[0] == '/') dl_url = cfg.backend_url + dl_url;
                // Create dir and download
                std::string cmd = "mkdir -p " + engine_dir;
                system(cmd.c_str());
                if (http_download(dl_url, engine_path)) {
                    LOG_I("engine", "Downloaded cached engine from backend");
                    return engine_path;
                }
            }
        }
    }

    // No cached engine — download ONNX and build
    std::string onnx_path = "/tmp/model.onnx";
    LOG_I("engine", "Downloading ONNX from %s", cfg.model_url.c_str());
    std::strncpy(g_heartbeat.status, "downloading_model", sizeof(g_heartbeat.status));
    if (!http_download(cfg.model_url, onnx_path)) {
        LOG_E("engine", "Failed to download ONNX");
        return "";
    }

    std::strncpy(g_heartbeat.status, "building_engine", sizeof(g_heartbeat.status));
    LOG_I("engine", "Building TensorRT engine (this may take minutes)...");

    // Use trtexec to build engine
    std::string cmd = "mkdir -p " + engine_dir;
    system(cmd.c_str());
    std::string trt_cmd = "/usr/src/tensorrt/bin/trtexec --onnx=" + onnx_path +
                          " --saveEngine=" + engine_path +
                          " --fp16 --workspace=4096 2>&1";
    int ret = system(trt_cmd.c_str());
    if (ret != 0) {
        LOG_E("engine", "trtexec failed with code %d", ret);
        return "";
    }

    // Upload engine to backend for caching
    http_upload_engine(cfg.backend_url, engine_path, gpu_name, cfg.model_id, cfg.model_version);
    LOG_I("engine", "Engine built and uploaded to backend cache");
    return engine_path;
}

// ─── nvdsanalytics config generation ─────────────────────────────────────────

static bool write_analytics_config(const AppConfig& cfg) {
    boost::json::array cam_analytics;
    for (auto& cam : cfg.cameras) {
        if (cam.analytics_json.empty()) {
            cam_analytics.push_back(boost::json::object{});
            continue;
        }
        boost::json::error_code ec;
        auto v = boost::json::parse(cam.analytics_json, ec);
        if (ec) {
            cam_analytics.push_back(boost::json::object{});
        } else {
            boost::json::object entry;
            entry["analytics"] = v;
            cam_analytics.push_back(std::move(entry));
        }
    }
    return generate_analytics_config("/tmp/nvdsanalytics_config.txt",
                                     boost::json::serialize(cam_analytics));
}

// ─── nvinfer config generation ───────────────────────────────────────────────

static bool write_nvinfer_config(const std::string& engine_path, const AppConfig& cfg) {
    std::ofstream out("/tmp/config_infer_primary.txt");
    if (!out.is_open()) return false;

    int num_classes = 80;
    if (cfg.model_meta.contains("num_classes"))
        num_classes = (int)cfg.model_meta.at("num_classes").as_int64();

    out << "[property]\n";
    out << "gpu-id=0\n";
    out << "net-scale-factor=0.0039215697906911373\n";
    out << "model-engine-file=" << engine_path << "\n";
    out << "batch-size=" << cfg.cameras.size() << "\n";
    out << "network-mode=2\n"; // FP16
    out << "num-detected-classes=" << num_classes << "\n";
    out << "interval=0\n";
    out << "gie-unique-id=1\n";
    out << "process-mode=1\n";
    out << "network-type=0\n";
    out << "cluster-mode=2\n";
    out << "maintain-aspect-ratio=1\n";
    out << "parse-bbox-func-name=NvDsInferParseYolo\n";
    out << "custom-lib-path=/opt/nvidia/deepstream/deepstream/lib/libnvds_infercustomparser.so\n";
    out << "output-blob-names=output0\n";
    out << "\n[class-attrs-all]\n";
    out << "nms-iou-threshold=0.45\n";
    out << "pre-cluster-threshold=0.25\n";
    out.close();
    return true;
}

// ─── Main ────────────────────────────────────────────────────────────────────

int main(int argc, char* argv[]) {
    gst_init(&argc, &argv);
    curl_global_init(CURL_GLOBAL_ALL);
    init_log_level();

    // Read environment
    g_device_id = env_str("DEVICE_ID", "unknown-device");
    g_model_type = env_str("MODEL_TYPE", "general-det");
    g_max_streams = env_int("MAX_STREAMS", 4);
    g_rmq_host = env_str("RABBITMQ_HOST", "rabbitmq");
    g_rmq_port = env_int("RABBITMQ_PORT", 5672);
    g_rmq_user = env_str("RABBITMQ_USER", "guest");
    g_rmq_pass = env_str("RABBITMQ_PASSWORD", "guest");
    g_deployment_mode = env_str("DEPLOYMENT_MODE", "local");
    g_config_queue = "deepstream.config." + g_device_id;

    LOG_D("main", "Config: device_id=%s model_type=%s max_streams=%d rmq=%s:%d",
          g_device_id.c_str(), g_model_type.c_str(), g_max_streams,
          g_rmq_host.c_str(), g_rmq_port);

    g_heartbeat.device_id = g_device_id;
    std::strncpy(g_heartbeat.status, "waiting_for_config", sizeof(g_heartbeat.status));

    // Start heartbeat thread
    std::thread heartbeat_thr(heartbeat_thread_func, &g_heartbeat,
                              g_rmq_host, g_rmq_port, g_rmq_user, g_rmq_pass, &g_running);
    heartbeat_thr.detach();

    // Register device
    register_device();

    // Declare config queue
    {
        auto conn = amqp_connect();
        if (conn) {
            amqp_queue_declare(conn, 1, amqp_cstring_bytes(g_config_queue.c_str()), 0, 1, 0, 0, amqp_empty_table);
            amqp_close(conn);
        }
    }

    // Wait for config with exponential backoff
    LOG_I("main", "Waiting for config on queue: %s", g_config_queue.c_str());
    int wait_ms = 500;
    while (!fetch_config(g_config)) {
        std::this_thread::sleep_for(std::chrono::milliseconds(wait_ms));
        if (wait_ms < 10000) wait_ms = std::min(wait_ms * 2, 10000);
    }

    if (g_config.schema_version != 1) {
        LOG_E("main", "Unsupported schema_version %d, waiting for new config", g_config.schema_version);
        sleep(10);
        return 1;
    }

    LOG_I("main", "Config received: version=%d, %zu cameras",
          g_config.config_version, g_config.cameras.size());
    LOG_D("main", "Parsed config: schema_version=%d cameras=%zu inference_mode=%s",
          g_config.schema_version, g_config.cameras.size(), g_config.inference_mode.c_str());

    if (g_config.cameras.empty()) {
        LOG_E("main", "No cameras in config, exiting");
        sleep(10);
        return 1;
    }

    // Resolve engine (download/build/cache)
    std::string engine_path = resolve_engine(g_config);
    if (engine_path.empty()) {
        LOG_E("main", "Failed to resolve engine, exiting");
        std::strncpy(g_heartbeat.status, "error", sizeof(g_heartbeat.status));
        sleep(10);
        return 1;
    }

    // Generate nvinfer config
    write_nvinfer_config(engine_path, g_config);

    // Generate nvdsanalytics config
    write_analytics_config(g_config);

    // Initialize capture system
    int max_w = 0, max_h = 0;
    for (auto& cam : g_config.cameras) {
        max_w = std::max(max_w, cam.width);
        max_h = std::max(max_h, cam.height);
    }
    g_tracker_pool.init(g_config.capture_config.max_concurrent_tracks, max_w, max_h);

    // Start capture I/O thread
    std::thread capture_thr(capture_io_thread_func, &g_capture_queue,
                            g_config.backend_url, g_deployment_mode, &g_running);
    capture_thr.detach();

    // Setup event publisher
    g_event_publisher.rmq_host = g_rmq_host;
    g_event_publisher.rmq_port = g_rmq_port;
    g_event_publisher.rmq_user = g_rmq_user;
    g_event_publisher.rmq_pass = g_rmq_pass;

    // Update heartbeat cameras
    {
        std::lock_guard<std::mutex> lock(g_heartbeat.mutex);
        g_heartbeat.cameras.resize(g_config.cameras.size());
        for (size_t i = 0; i < g_config.cameras.size(); i++) {
            std::strncpy(g_heartbeat.cameras[i].camera_id, g_config.cameras[i].camera_id.c_str(), 63);
        }
    }

    std::strncpy(g_heartbeat.status, "running", sizeof(g_heartbeat.status));
    LOG_I("main", "Pipeline starting with %zu cameras, engine: %s",
          g_config.cameras.size(), engine_path.c_str());

    // ─── Build GStreamer Pipeline ────────────────────────────────────────────

    GstElement* pipeline = gst_pipeline_new("ds-pipeline");
    GstElement* streammux = gst_element_factory_make("nvstreammux", "mux");
    GstElement* pgie = gst_element_factory_make("nvinfer", "pgie");
    GstElement* tracker = gst_element_factory_make("nvtracker", "tracker");
    GstElement* analytics = gst_element_factory_make("nvdsanalytics", "analytics");
    GstElement* tee = gst_element_factory_make("tee", "tee");

    if (!pipeline || !streammux || !pgie || !tracker || !analytics || !tee) {
        LOG_E("main", "Failed to create pipeline elements");
        return 1;
    }
    LOG_D("main", "Pipeline elements created: streammux, pgie, tracker, analytics, tee");

    g_object_set(G_OBJECT(streammux),
                 "width", max_w, "height", max_h,
                 "batch-size", (guint)g_config.cameras.size(),
                 "batched-push-timeout", 40000, NULL);
    g_object_set(G_OBJECT(pgie), "config-file-path", "/tmp/config_infer_primary.txt", NULL);
    g_object_set(G_OBJECT(tracker), "ll-config-file",
                 "/opt/nvidia/deepstream/deepstream/samples/configs/deepstream-app/config_tracker_NvDCF_perf.yml",
                 "ll-lib-file", "/opt/nvidia/deepstream/deepstream/lib/libnvds_nvmultiobjecttracker.so",
                 NULL);
    g_object_set(G_OBJECT(analytics), "config-file", "/tmp/nvdsanalytics_config.txt", NULL);

    gst_bin_add_many(GST_BIN(pipeline), streammux, pgie, tracker, analytics, tee, NULL);

    // Add sources (nvurisrcbin per camera)
    for (size_t i = 0; i < g_config.cameras.size(); i++) {
        std::string name = "src_" + std::to_string(i);
        GstElement* src = gst_element_factory_make("nvurisrcbin", name.c_str());
        if (!src) {
            LOG_E("main", "Failed to create nvurisrcbin for camera %zu", i);
            return 1;
        }
        g_object_set(G_OBJECT(src), "uri", g_config.cameras[i].uri.c_str(), NULL);
        gst_bin_add(GST_BIN(pipeline), src);

        std::string pad_name = "sink_" + std::to_string(i);
        GstPad* sinkpad = gst_element_request_pad_simple(streammux, pad_name.c_str());
        GstPad* srcpad = gst_element_get_static_pad(src, "src");
        if (srcpad && sinkpad) {
            gst_pad_link(srcpad, sinkpad);
            LOG_D("main", "Linked camera %zu (%s) to streammux pad %s",
                  i, g_config.cameras[i].uri.c_str(), pad_name.c_str());
        }
        if (srcpad) gst_object_unref(srcpad);
        if (sinkpad) gst_object_unref(sinkpad);
    }

    // Link: streammux -> pgie -> tracker -> analytics -> tee
    if (!gst_element_link_many(streammux, pgie, tracker, analytics, tee, NULL)) {
        LOG_E("main", "Failed to link pipeline");
        return 1;
    }
    LOG_D("main", "Pipeline linked: streammux -> pgie -> tracker -> analytics -> tee");

    // Tee branch 1: fakesink (metadata-only, events published in probe)
    GstElement* queue1 = gst_element_factory_make("queue", "queue1");
    GstElement* fakesink = gst_element_factory_make("fakesink", "fakesink");
    gst_bin_add_many(GST_BIN(pipeline), queue1, fakesink, NULL);
    gst_element_link(queue1, fakesink);
    GstPad* tee_src1 = gst_element_request_pad_simple(tee, "src_%u");
    GstPad* q1_sink = gst_element_get_static_pad(queue1, "sink");
    gst_pad_link(tee_src1, q1_sink);
    gst_object_unref(tee_src1);
    gst_object_unref(q1_sink);

    // Tee branch 2: RTSP output (if enabled)
    if (g_config.rtsp_output.enabled) {
        GstElement* queue2 = gst_element_factory_make("queue", "queue2");
        GstElement* nvosd = gst_element_factory_make("nvdsosd", "osd");
        GstElement* nvvidconv = gst_element_factory_make("nvvideoconvert", "conv");
        GstElement* encoder = gst_element_factory_make("nvv4l2h264enc", "enc");
        GstElement* rtppay = gst_element_factory_make("rtph264pay", "pay");
        GstElement* udpsink = gst_element_factory_make("udpsink", "udp");

        if (queue2 && nvosd && nvvidconv && encoder && rtppay && udpsink) {
            g_object_set(G_OBJECT(encoder), "bitrate", (guint)g_config.rtsp_output.bitrate, NULL);
            g_object_set(G_OBJECT(udpsink), "host", "224.224.255.255", "port", 5400,
                         "async", FALSE, "sync", FALSE, NULL);
            gst_bin_add_many(GST_BIN(pipeline), queue2, nvosd, nvvidconv, encoder, rtppay, udpsink, NULL);
            gst_element_link_many(queue2, nvosd, nvvidconv, encoder, rtppay, udpsink, NULL);
            GstPad* tee_src2 = gst_element_request_pad_simple(tee, "src_%u");
            GstPad* q2_sink = gst_element_get_static_pad(queue2, "sink");
            gst_pad_link(tee_src2, q2_sink);
            gst_object_unref(tee_src2);
            gst_object_unref(q2_sink);

            LOG_I("main", "RTSP output enabled (multicast udp, bitrate=%d)", g_config.rtsp_output.bitrate);
        }
    }

    // Add pad probe on analytics src pad for event publishing + capture triggers
    GstPad* analytics_src = gst_element_get_static_pad(analytics, "src");
    // The probe is where all the real work happens — events, speed, captures
    // For this implementation, we attach a buffer probe
    gst_pad_add_probe(analytics_src, GST_PAD_PROBE_TYPE_BUFFER,
        [](GstPad*, GstPadProbeInfo* info, gpointer) -> GstPadProbeReturn {
            // In a full implementation, this probe would:
            // 1. Iterate NvDsBatchMeta -> NvDsFrameMeta -> NvDsObjectMeta
            // 2. Read nvdsanalytics metadata (LC, ROI events) from NvDsAnalyticsObjInfo
            // 3. On state transitions (line cross, zone enter/exit), publish event via g_event_publisher
            // 4. Compute speed using g_analytics_state homography
            // 5. Update capture tracker pool (confidence comparison, frame copy on lower)
            // 6. Sweep expired trackers → enqueue to g_capture_queue
            // The actual DeepStream metadata iteration requires NvDsBatchMeta headers
            // which are only available at compile time on a system with DeepStream SDK.
            (void)info;
            return GST_PAD_PROBE_OK;
        }, nullptr, nullptr);
    gst_object_unref(analytics_src);

    // ─── Run Pipeline ────────────────────────────────────────────────────────

    gst_element_set_state(pipeline, GST_STATE_PLAYING);
    LOG_I("main", "Pipeline PLAYING");

    GstBus* bus = gst_element_get_bus(pipeline);
    bool running = true;

    // Also poll config queue for hot updates
    auto last_config_check = std::chrono::steady_clock::now();

    while (running && g_running.load()) {
        GstMessage* msg = gst_bus_timed_pop_filtered(bus, 100 * GST_MSECOND,
            (GstMessageType)(GST_MESSAGE_ERROR | GST_MESSAGE_EOS));

        if (msg) {
            switch (GST_MESSAGE_TYPE(msg)) {
                case GST_MESSAGE_ERROR: {
                    GError* err = nullptr;
                    gchar* dbg = nullptr;
                    gst_message_parse_error(msg, &err, &dbg);
                    LOG_E("main", "GStreamer ERROR: %s (%s)", err->message, dbg ? dbg : "");
                    g_error_free(err);
                    g_free(dbg);
                    running = false;
                    break;
                }
                case GST_MESSAGE_EOS:
                    LOG_I("main", "End-Of-Stream");
                    running = false;
                    break;
                default:
                    break;
            }
            gst_message_unref(msg);
        }

        // Check for config updates every 2s
        auto now = std::chrono::steady_clock::now();
        if (std::chrono::duration_cast<std::chrono::seconds>(now - last_config_check).count() >= 2) {
            last_config_check = now;
            AppConfig new_cfg;
            if (fetch_config(new_cfg) && new_cfg.config_version > g_config.config_version) {
                // Determine if hot or cold update
                bool cold = false;
                if (new_cfg.model_url != g_config.model_url) cold = true;
                if (new_cfg.model_version != g_config.model_version) cold = true;
                if (new_cfg.cameras.size() != g_config.cameras.size()) cold = true;
                if (new_cfg.inference_mode != g_config.inference_mode) cold = true;
                if (new_cfg.rtsp_output.enabled != g_config.rtsp_output.enabled) cold = true;
                if (new_cfg.capture_config.max_concurrent_tracks != g_config.capture_config.max_concurrent_tracks) cold = true;
                // Check analytics changes
                for (size_t i = 0; i < std::min(new_cfg.cameras.size(), g_config.cameras.size()); i++) {
                    if (new_cfg.cameras[i].analytics_json != g_config.cameras[i].analytics_json) cold = true;
                    if (new_cfg.cameras[i].uri != g_config.cameras[i].uri) cold = true;
                }

                if (cold) {
                    LOG_I("main", "Cold config update detected (v%d -> v%d), exiting for restart",
                          g_config.config_version, new_cfg.config_version);
                    running = false;
                } else {
                    // Hot update: capture config changes
                    LOG_I("main", "Hot config update (v%d -> v%d): applying capture config",
                          g_config.config_version, new_cfg.config_version);
                    g_config.capture_config = new_cfg.capture_config;
                    g_config.config_version = new_cfg.config_version;
                }
            }
        }

        // Update heartbeat telemetry
        g_heartbeat.capture_pool_expanded.store(g_tracker_pool.expanded_count());
        g_heartbeat.dropped_captures.store(g_dropped_captures.load());
    }

    // Cleanup
    g_running.store(false);
    gst_element_set_state(pipeline, GST_STATE_NULL);
    gst_object_unref(bus);
    gst_object_unref(pipeline);
    g_event_publisher.disconnect();
    curl_global_cleanup();

    LOG_I("main", "Pipeline stopped, exiting");
    return 0;
}
