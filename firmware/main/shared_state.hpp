#pragma once

#include <atomic>
#include <cstdint>
#include <mutex>
#include <vector>

namespace telepresence {

enum class DisplayMode : std::uint8_t {
    Face = 0,
    Video = 1,
    VideoPrivacy = 2,
};

inline bool is_video_mode(DisplayMode mode) noexcept
{
    return mode == DisplayMode::Video || mode == DisplayMode::VideoPrivacy;
}

enum class BoardKind : std::uint8_t {
    Unknown = 0,
    M5Base = 1,
    TakaoBase = 2,
};

enum class Expression : std::uint8_t {
    Neutral = 0,
    Happy = 1,
    Sleepy = 2,
    Surprised = 3,
    Sad = 4,
    Angry = 5,
    Doubt = 6,
};

enum class LedMode : std::uint8_t {
    Off = 0,
    Rainbow = 1,
};

struct SharedState {
    // Board / Hardware capabilities
    std::atomic<std::uint8_t> board_kind{static_cast<std::uint8_t>(BoardKind::Unknown)};
    std::atomic<bool> camera_ok{false};
    std::atomic<bool> servo_ok{false};
    std::atomic<std::int8_t> battery_pct{-1};

    // Display mode (0 = Face, 1 = Video)
    std::atomic<std::uint8_t> display_mode{static_cast<std::uint8_t>(DisplayMode::Face)};
    std::atomic<bool> mode_toast_pending{false};
    std::atomic<std::uint8_t> mode_changed_source{0}; // 0=touch, 1=pc
    std::atomic<bool> mode_notify_pending{false};
    std::atomic<bool> state_notify_pending{false};

    // Camera streaming control
    std::atomic<bool> camera_enabled{false};
    std::atomic<std::uint8_t> camera_fps_max{8};
    std::atomic<std::uint8_t> camera_quality{70}; // frame2jpg quality 10..95 (higher = better)

    // Servo target & limits (degrees * 10 for atomic precision)
    std::atomic<std::int16_t> target_yaw_x10{0};
    std::atomic<std::int16_t> target_pitch_x10{0};
    std::atomic<std::int16_t> current_yaw_x10{0};
    std::atomic<std::int16_t> current_pitch_x10{0};
    std::atomic<std::uint16_t> servo_speed{220};

    std::atomic<std::int16_t> yaw_min_deg{-75};
    std::atomic<std::int16_t> yaw_max_deg{75};
    std::atomic<std::int16_t> pitch_min_deg{-10};
    std::atomic<std::int16_t> pitch_max_deg{90};
    std::atomic<std::uint16_t> yaw_zero_raw{460};
    std::atomic<std::uint16_t> pitch_zero_raw{620};
    std::atomic<std::uint16_t> auto_home_sec{0};
    std::atomic<std::uint32_t> last_servo_cmd_ms{0};

    // Lip-sync & Avatar expression
    std::atomic<std::uint8_t> mouth_open_u8{0};
    std::atomic<std::uint8_t> expression{static_cast<std::uint8_t>(Expression::Neutral)};
    std::atomic<std::uint32_t> last_lip_sync_ms{0};

    // Centered expression reaction popup overlay (for VIDEO / VIDEO_PRIVACY modes)
    std::atomic<std::uint8_t> expr_popup_expr{static_cast<std::uint8_t>(Expression::Neutral)};
    std::atomic<std::uint16_t> expr_popup_duration_ms{2600};
    std::atomic<std::uint32_t> expr_popup_seq{0};

    // Connection liveness
    std::atomic<std::uint32_t> last_pc_rx_ms{0};

    // Speaker beep & master SE/dance volume (0=mute..255=max, default 140=Medium)
    std::atomic<bool> beep_pending{false};
    std::atomic<std::uint16_t> beep_freq_hz{880};
    std::atomic<std::uint16_t> beep_duration_ms{100};
    std::atomic<std::uint8_t> speaker_volume{140};
    std::atomic<bool> volume_sample_pending{false};

    // M5_BASE RGB LED bar control (handled exclusively by display_task on m5::In_I2C)
    std::atomic<std::uint8_t> led_mode{static_cast<std::uint8_t>(LedMode::Off)};
    std::atomic<std::uint8_t> led_brightness{100};

    // Dopagaki Dance Mode (138 BPM synchronized servo + disco display + LED + 8-bit speaker)
    std::atomic<bool> dance_active{false};
    std::atomic<bool> dance_sound_enabled{true};
    std::atomic<std::uint32_t> dance_start_ms{0};

    // Incoming JPEG video frame from PC (protected by video_mutex)
    static constexpr std::uint8_t kVideoFlagPrivacy = 0x01;
    std::mutex video_mutex;
    std::vector<std::uint8_t> video_jpeg;
    std::uint8_t video_flags{0};
    std::uint32_t video_seq{0};
    std::uint32_t last_video_ms{0};

    void set_video_frame(const std::uint8_t* data, std::size_t len, std::uint8_t flags,
                         std::uint32_t now_ms)
    {
        std::lock_guard<std::mutex> lock(video_mutex);
        video_jpeg.assign(data, data + len);
        video_flags = flags;
        ++video_seq;
        last_video_ms = now_ms;
    }

    bool copy_video_frame(std::vector<std::uint8_t>& out, std::uint32_t& last_seq,
                          std::uint32_t& out_ts_ms, std::uint8_t& out_flags)
    {
        std::lock_guard<std::mutex> lock(video_mutex);
        out_ts_ms = last_video_ms;
        out_flags = video_flags;
        if (video_seq == last_seq || video_jpeg.empty()) {
            return false;
        }
        out = video_jpeg;
        last_seq = video_seq;
        return true;
    }

    void request_mode(DisplayMode mode, std::uint8_t source)
    {
        const auto next = static_cast<std::uint8_t>(mode);
        const auto prev = display_mode.exchange(next, std::memory_order_acq_rel);
        if (prev != next) {
            mode_changed_source.store(source, std::memory_order_relaxed);
            mode_toast_pending.store(true, std::memory_order_release);
            mode_notify_pending.store(true, std::memory_order_release);
        }
        state_notify_pending.store(true, std::memory_order_release);
    }

    void clamp_and_set_servo_target(float yaw_deg, float pitch_deg, std::uint16_t speed,
                                    std::uint32_t now_ms)
    {
        const float y_min = static_cast<float>(yaw_min_deg.load(std::memory_order_relaxed));
        const float y_max = static_cast<float>(yaw_max_deg.load(std::memory_order_relaxed));
        const float p_min = static_cast<float>(pitch_min_deg.load(std::memory_order_relaxed));
        const float p_max = static_cast<float>(pitch_max_deg.load(std::memory_order_relaxed));

        if (yaw_deg < y_min) yaw_deg = y_min;
        if (yaw_deg > y_max) yaw_deg = y_max;
        if (pitch_deg < p_min) pitch_deg = p_min;
        if (pitch_deg > p_max) pitch_deg = p_max;

        target_yaw_x10.store(static_cast<std::int16_t>(yaw_deg * 10.0f),
                             std::memory_order_relaxed);
        target_pitch_x10.store(static_cast<std::int16_t>(pitch_deg * 10.0f),
                               std::memory_order_relaxed);
        if (speed > 0) {
            servo_speed.store(speed, std::memory_order_relaxed);
        }
        last_servo_cmd_ms.store(now_ms, std::memory_order_relaxed);
        state_notify_pending.store(true, std::memory_order_release);
    }
};

} // namespace telepresence
