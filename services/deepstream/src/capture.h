#pragma once

#include <atomic>
#include <cstdint>
#include <cstring>
#include <string>
#include <vector>
#include <mutex>

struct BboxInfo {
    char class_name[64];
    float bbox[4]; // x1, y1, x2, y2 pixel coords
    float score;
    char tracker_id[64];
};

struct CaptureSlot {
    alignas(64) std::atomic<bool> active{false};
    std::atomic<bool> io_complete{false};

    char tracker_id[64]{};
    char camera_id[64]{};
    char class_name[64]{};
    float min_confidence{1.0f};
    float bbox[4]{};
    uint64_t frames_since_last_seen{0};
    int64_t timestamp_ns{0};

    BboxInfo all_bboxes[128];
    int bbox_count{0};

    uint8_t* frame_data{nullptr};
    int frame_width{0};
    int frame_height{0};

    void reset() {
        active.store(false, std::memory_order_release);
        io_complete.store(false, std::memory_order_release);
        tracker_id[0] = '\0';
        camera_id[0] = '\0';
        class_name[0] = '\0';
        min_confidence = 1.0f;
        frames_since_last_seen = 0;
        bbox_count = 0;
    }
};

struct CaptureJob {
    CaptureSlot* slot;
    char camera_id[64];
    char device_id[64];
    int target_dataset_id;
};

// Lock-free SPSC ring buffer
class SpscQueue {
public:
    explicit SpscQueue(size_t capacity)
        : capacity_(capacity), buffer_(capacity) {}

    bool try_push(const CaptureJob& job) {
        size_t head = head_.load(std::memory_order_relaxed);
        size_t next = (head + 1) % capacity_;
        if (next == tail_.load(std::memory_order_acquire)) return false;
        buffer_[head] = job;
        head_.store(next, std::memory_order_release);
        return true;
    }

    bool try_pop(CaptureJob& job) {
        size_t tail = tail_.load(std::memory_order_relaxed);
        if (tail == head_.load(std::memory_order_acquire)) return false;
        job = buffer_[tail];
        tail_.store((tail + 1) % capacity_, std::memory_order_release);
        return true;
    }

private:
    size_t capacity_;
    std::vector<CaptureJob> buffer_;
    alignas(64) std::atomic<size_t> head_{0};
    alignas(64) std::atomic<size_t> tail_{0};
};

// Tracker frame pool with dynamic expansion
class TrackerPool {
public:
    TrackerPool() = default;

    void init(int initial_slots, int max_width, int max_height) {
        max_width_ = max_width;
        max_height_ = max_height;
        frame_size_ = max_width * max_height * 3;
        expand(initial_slots);
    }

    CaptureSlot* find_tracker(const char* tracker_id) {
        std::lock_guard<std::mutex> lock(mutex_);
        for (auto* slot : slots_) {
            if (slot->active.load(std::memory_order_acquire) &&
                std::strcmp(slot->tracker_id, tracker_id) == 0) {
                return slot;
            }
        }
        return nullptr;
    }

    CaptureSlot* allocate(const char* tracker_id) {
        std::lock_guard<std::mutex> lock(mutex_);
        // Try to find a free slot
        for (auto* slot : slots_) {
            if (!slot->active.load(std::memory_order_acquire) &&
                slot->io_complete.load(std::memory_order_acquire)) {
                slot->reset();
                std::strncpy(slot->tracker_id, tracker_id, sizeof(slot->tracker_id) - 1);
                slot->active.store(true, std::memory_order_release);
                return slot;
            }
        }
        // Also try slots that were never used (io_complete defaults to false but not active)
        for (auto* slot : slots_) {
            if (!slot->active.load(std::memory_order_acquire)) {
                slot->reset();
                slot->io_complete.store(true, std::memory_order_release);
                std::strncpy(slot->tracker_id, tracker_id, sizeof(slot->tracker_id) - 1);
                slot->active.store(true, std::memory_order_release);
                return slot;
            }
        }
        // Pool full — expand
        expand(slots_.size());
        pool_expanded_count_++;
        auto* slot = slots_.back();
        slot->reset();
        slot->io_complete.store(true, std::memory_order_release);
        std::strncpy(slot->tracker_id, tracker_id, sizeof(slot->tracker_id) - 1);
        slot->active.store(true, std::memory_order_release);
        return slot;
    }

    int max_width() const { return max_width_; }
    int max_height() const { return max_height_; }
    size_t frame_size() const { return frame_size_; }
    int expanded_count() const { return pool_expanded_count_; }

    // Get all active slots for sweep
    void get_active_slots(std::vector<CaptureSlot*>& out) {
        std::lock_guard<std::mutex> lock(mutex_);
        out.clear();
        for (auto* slot : slots_) {
            if (slot->active.load(std::memory_order_acquire)) {
                out.push_back(slot);
            }
        }
    }

private:
    void expand(size_t count) {
        if (count == 0) count = 4;
        for (size_t i = 0; i < count; i++) {
            auto* slot = new CaptureSlot();
            slot->frame_data = new uint8_t[frame_size_];
            slot->frame_width = max_width_;
            slot->frame_height = max_height_;
            slots_.push_back(slot);
        }
    }

    std::mutex mutex_;
    std::vector<CaptureSlot*> slots_;
    int max_width_{1920};
    int max_height_{1080};
    size_t frame_size_{1920 * 1080 * 3};
    int pool_expanded_count_{0};
};

// Capture I/O thread interface
void capture_io_thread_func(SpscQueue* queue, const std::string& backend_url,
                            const std::string& deployment_mode, std::atomic<bool>* running);
