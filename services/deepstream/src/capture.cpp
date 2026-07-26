#include "capture.h"
#include "log.h"
#include <jpeglib.h>
#include <curl/curl.h>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <chrono>
#include <thread>
#include <sys/stat.h>

static std::string generate_uuid() {
    char buf[37];
    FILE* f = fopen("/proc/sys/kernel/random/uuid", "r");
    if (f) {
        if (fgets(buf, sizeof(buf), f)) {}
        fclose(f);
        buf[36] = '\0';
        return std::string(buf);
    }
    auto now = std::chrono::steady_clock::now().time_since_epoch().count();
    snprintf(buf, sizeof(buf), "%016lx%016lx", (unsigned long)now, (unsigned long)rand());
    return std::string(buf, 32);
}

static bool encode_jpeg(const uint8_t* rgb_data, int width, int height,
                        int x1, int y1, int x2, int y2,
                        std::vector<uint8_t>& out) {
    if (x1 < 0) x1 = 0;
    if (y1 < 0) y1 = 0;
    if (x2 > width) x2 = width;
    if (y2 > height) y2 = height;
    int crop_w = x2 - x1;
    int crop_h = y2 - y1;
    if (crop_w <= 0 || crop_h <= 0) return false;
    LOG_D("capture", "Encoding JPEG: region=(%d,%d)-(%d,%d) crop=%dx%d from %dx%d",
          x1, y1, x2, y2, crop_w, crop_h, width, height);

    struct jpeg_compress_struct cinfo;
    struct jpeg_error_mgr jerr;
    cinfo.err = jpeg_std_error(&jerr);
    jpeg_create_compress(&cinfo);

    unsigned char* mem_buf = nullptr;
    unsigned long mem_size = 0;
    jpeg_mem_dest(&cinfo, &mem_buf, &mem_size);

    cinfo.image_width = crop_w;
    cinfo.image_height = crop_h;
    cinfo.input_components = 3;
    cinfo.in_color_space = JCS_RGB;
    jpeg_set_defaults(&cinfo);
    jpeg_set_quality(&cinfo, 85, TRUE);
    jpeg_start_compress(&cinfo, TRUE);

    std::vector<uint8_t> row_buf(crop_w * 3);
    while (cinfo.next_scanline < cinfo.image_height) {
        int src_y = y1 + cinfo.next_scanline;
        const uint8_t* src_row = rgb_data + (src_y * width + x1) * 3;
        std::memcpy(row_buf.data(), src_row, crop_w * 3);
        uint8_t* row_ptr = row_buf.data();
        jpeg_write_scanlines(&cinfo, &row_ptr, 1);
    }
    jpeg_finish_compress(&cinfo);
    jpeg_destroy_compress(&cinfo);

    out.assign(mem_buf, mem_buf + mem_size);
    free(mem_buf);
    return true;
}

static bool write_file(const std::string& path, const std::vector<uint8_t>& data) {
    FILE* f = fopen(path.c_str(), "wb");
    if (!f) return false;
    fwrite(data.data(), 1, data.size(), f);
    fclose(f);
    return true;
}

static void ensure_dir(const std::string& path) {
    mkdir(path.c_str(), 0755);
}

static bool http_post_capture(const std::string& backend_url,
                              const std::vector<uint8_t>& frame_jpeg,
                              const std::vector<uint8_t>& crop_jpeg,
                              const std::string& metadata_json) {
    CURL* curl = curl_easy_init();
    if (!curl) return false;

    std::string url = backend_url + "/api/captures/upload/";
    LOG_D("capture", "Uploading capture to %s (frame=%zu bytes, crop=%zu bytes)",
          url.c_str(), frame_jpeg.size(), crop_jpeg.size());
    curl_easy_setopt(curl, CURLOPT_URL, url.c_str());

    curl_mime* mime = curl_mime_init(curl);

    curl_mimepart* part = curl_mime_addpart(mime);
    curl_mime_name(part, "full_frame");
    curl_mime_data(part, (const char*)frame_jpeg.data(), frame_jpeg.size());
    curl_mime_filename(part, "frame.jpg");
    curl_mime_type(part, "image/jpeg");

    part = curl_mime_addpart(mime);
    curl_mime_name(part, "crop");
    curl_mime_data(part, (const char*)crop_jpeg.data(), crop_jpeg.size());
    curl_mime_filename(part, "crop.jpg");
    curl_mime_type(part, "image/jpeg");

    part = curl_mime_addpart(mime);
    curl_mime_name(part, "metadata");
    curl_mime_data(part, metadata_json.c_str(), metadata_json.size());
    curl_mime_type(part, "application/json");

    curl_easy_setopt(curl, CURLOPT_MIMEPOST, mime);
    curl_easy_setopt(curl, CURLOPT_TIMEOUT, 30L);

    CURLcode res = curl_easy_perform(curl);
    curl_mime_free(mime);
    curl_easy_cleanup(curl);
    if (res != CURLE_OK) {
        LOG_E("capture", "HTTP upload failed: %s", curl_easy_strerror(res));
        return false;
    }
    LOG_D("capture", "HTTP upload succeeded");
    return true;
}

void capture_io_thread_func(SpscQueue* queue, const std::string& backend_url,
                            const std::string& deployment_mode, std::atomic<bool>* running) {
    bool is_local = (deployment_mode == "local");

    if (is_local) {
        ensure_dir("/data/captures");
        ensure_dir("/data/captures/frames");
        ensure_dir("/data/captures/crops");
    }

    while (running->load(std::memory_order_acquire)) {
        CaptureJob job;
        if (!queue->try_pop(job)) {
            std::this_thread::sleep_for(std::chrono::milliseconds(5));
            continue;
        }

        CaptureSlot* slot = job.slot;
        if (!slot || !slot->frame_data) {
            slot->io_complete.store(true, std::memory_order_release);
            continue;
        }

        LOG_D("capture", "Processing job: camera=%s class=%s tracker=%s",
              slot->camera_id, slot->class_name, slot->tracker_id);

        std::string uuid = generate_uuid();
        std::string class_name(slot->class_name);

        // Encode full frame
        std::vector<uint8_t> frame_jpeg;
        encode_jpeg(slot->frame_data, slot->frame_width, slot->frame_height,
                    0, 0, slot->frame_width, slot->frame_height, frame_jpeg);

        // Encode crop
        int x1 = (int)slot->bbox[0], y1 = (int)slot->bbox[1];
        int x2 = (int)slot->bbox[2], y2 = (int)slot->bbox[3];
        std::vector<uint8_t> crop_jpeg;
        encode_jpeg(slot->frame_data, slot->frame_width, slot->frame_height,
                    x1, y1, x2, y2, crop_jpeg);

        LOG_D("capture", "Encoded frame=%zu bytes crop=%zu bytes", frame_jpeg.size(), crop_jpeg.size());

        // Build metadata JSON
        std::string metadata = "{";
        metadata += "\"device_id\":\"" + std::string(job.device_id) + "\",";
        metadata += "\"camera_id\":\"" + std::string(slot->camera_id) + "\",";
        metadata += "\"tracker_id\":\"" + std::string(slot->tracker_id) + "\",";
        metadata += "\"class\":\"" + class_name + "\",";
        metadata += "\"confidence\":" + std::to_string(slot->min_confidence) + ",";
        metadata += "\"timestamp\":\"" + std::to_string(slot->timestamp_ns) + "\",";
        metadata += "\"target_dataset_id\":" + std::to_string(job.target_dataset_id) + ",";
        metadata += "\"all_bboxes\":[";
        for (int i = 0; i < slot->bbox_count; i++) {
            if (i > 0) metadata += ",";
            metadata += "{\"class\":\"" + std::string(slot->all_bboxes[i].class_name) + "\",";
            metadata += "\"bbox\":[" + std::to_string((int)slot->all_bboxes[i].bbox[0]) + "," +
                        std::to_string((int)slot->all_bboxes[i].bbox[1]) + "," +
                        std::to_string((int)slot->all_bboxes[i].bbox[2]) + "," +
                        std::to_string((int)slot->all_bboxes[i].bbox[3]) + "],";
            metadata += "\"score\":" + std::to_string(slot->all_bboxes[i].score) + ",";
            metadata += "\"tracker_id\":\"" + std::string(slot->all_bboxes[i].tracker_id) + "\"}";
        }
        metadata += "]}";

        if (is_local) {
            std::string frame_path = "captures/frames/" + class_name + "_" + uuid + ".jpg";
            std::string crop_path = "captures/crops/" + class_name + "_" + uuid + ".jpg";
            write_file("/data/" + frame_path, frame_jpeg);
            write_file("/data/" + crop_path, crop_jpeg);
            LOG_D("capture", "Wrote local: /data/%s and /data/%s", frame_path.c_str(), crop_path.c_str());
            // TODO: publish metadata to deepstream.captures AMQP queue
        } else {
            if (!http_post_capture(backend_url, frame_jpeg, crop_jpeg, metadata)) {
                LOG_E("capture", "Failed to upload capture for tracker=%s", slot->tracker_id);
            }
        }

        slot->io_complete.store(true, std::memory_order_release);
    }
}
