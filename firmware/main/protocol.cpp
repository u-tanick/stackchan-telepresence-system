#include "protocol.hpp"

#include <algorithm>
#include <array>
#include <cstdarg>
#include <cstdio>
#include <cstring>
#include <driver/usb_serial_jtag.h>
#include <esp_log.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <vector>

namespace telepresence {

namespace {

constexpr const char* kTag = "proto";
constexpr std::uint8_t kMagic[4] = {0x53, 0x54, 0x50, 0x01}; // "STP\x01"
constexpr std::size_t kMaxPayloadBytes = 49152;
constexpr std::size_t kUsbRxBufSize = 32768;
constexpr std::size_t kUsbTxBufSize = 32768;

Protocol* g_proto_for_log = nullptr;
thread_local bool g_in_log_hook = false;

std::uint32_t now_ms()
{
    return static_cast<std::uint32_t>(esp_timer_get_time() / 1000ULL);
}

std::uint16_t read_u16_le(const std::uint8_t* p)
{
    return static_cast<std::uint16_t>(p[0]) | (static_cast<std::uint16_t>(p[1]) << 8);
}

std::int16_t read_i16_le(const std::uint8_t* p)
{
    return static_cast<std::int16_t>(read_u16_le(p));
}

std::uint32_t read_u32_le(const std::uint8_t* p)
{
    return static_cast<std::uint32_t>(p[0]) | (static_cast<std::uint32_t>(p[1]) << 8) |
           (static_cast<std::uint32_t>(p[2]) << 16) | (static_cast<std::uint32_t>(p[3]) << 24);
}

void write_u16_le(std::uint8_t* p, std::uint16_t v)
{
    p[0] = static_cast<std::uint8_t>(v & 0xFF);
    p[1] = static_cast<std::uint8_t>((v >> 8) & 0xFF);
}

void write_i16_le(std::uint8_t* p, std::int16_t v)
{
    write_u16_le(p, static_cast<std::uint16_t>(v));
}

void write_u32_le(std::uint8_t* p, std::uint32_t v)
{
    p[0] = static_cast<std::uint8_t>(v & 0xFF);
    p[1] = static_cast<std::uint8_t>((v >> 8) & 0xFF);
    p[2] = static_cast<std::uint8_t>((v >> 16) & 0xFF);
    p[3] = static_cast<std::uint8_t>((v >> 24) & 0xFF);
}

int framed_log_vprintf(const char* fmt, va_list args)
{
    if (g_in_log_hook || g_proto_for_log == nullptr) {
        return 0;
    }
    g_in_log_hook = true;
    char buf[256];
    int n = std::vsnprintf(buf, sizeof(buf), fmt, args);
    if (n > 0) {
        std::size_t len = static_cast<std::size_t>(n);
        if (len >= sizeof(buf)) len = sizeof(buf) - 1;
        while (len > 0 && (buf[len - 1] == '\n' || buf[len - 1] == '\r')) {
            --len;
        }
        if (len > 0) {
            g_proto_for_log->send_frame(MsgType::Log, reinterpret_cast<const std::uint8_t*>(buf), len);
        }
    }
    g_in_log_hook = false;
    return n;
}

} // namespace

std::uint16_t Protocol::crc16_ccitt(const std::uint8_t* data, std::size_t len) noexcept
{
    std::uint16_t crc = 0xFFFF;
    for (std::size_t i = 0; i < len; ++i) {
        crc ^= static_cast<std::uint16_t>(data[i]) << 8;
        for (int bit = 0; bit < 8; ++bit) {
            if ((crc & 0x8000) != 0) {
                crc = static_cast<std::uint16_t>((crc << 1) ^ 0x1021);
            } else {
                crc = static_cast<std::uint16_t>(crc << 1);
            }
        }
    }
    return crc;
}

bool Protocol::begin(SharedState* state)
{
    state_ = state;

    usb_serial_jtag_driver_config_t usb_cfg = {
        .tx_buffer_size = kUsbTxBufSize,
        .rx_buffer_size = kUsbRxBufSize,
    };

    // Route all future ESP_LOG calls into framed MSG_LOG packets so raw log
    // text never interleaves with binary frames once the driver is installed.
    g_proto_for_log = this;
    esp_log_set_vprintf(framed_log_vprintf);

    if (usb_serial_jtag_driver_install(&usb_cfg) != ESP_OK) {
        return false;
    }
    driver_installed_ = true;
    return true;
}

void Protocol::start_task()
{
    xTaskCreatePinnedToCore(
        +[](void* arg) { static_cast<Protocol*>(arg)->rx_task_loop(); },
        "proto_rx", 6144, this, 5, nullptr, 0);
}

bool Protocol::write_all(const std::uint8_t* data, std::size_t len)
{
    if (!driver_installed_ || !usb_serial_jtag_is_connected()) {
        return false;
    }
    std::size_t sent = 0;
    while (sent < len) {
        const std::size_t chunk = std::min<std::size_t>(len - sent, 1024);
        const int n = usb_serial_jtag_write_bytes(data + sent, chunk, pdMS_TO_TICKS(100));
        if (n <= 0) {
            return false;
        }
        sent += static_cast<std::size_t>(n);
    }
    return true;
}

bool Protocol::send_frame(MsgType type, const std::uint8_t* payload, std::size_t len,
                          std::uint8_t flags)
{
    if (!driver_installed_ || !usb_serial_jtag_is_connected()) {
        return false;
    }
    if (len > kMaxPayloadBytes) {
        return false;
    }

    std::lock_guard<std::mutex> lock(tx_mutex_);

    std::uint8_t hdr[12];
    std::memcpy(hdr, kMagic, 4);
    hdr[4] = static_cast<std::uint8_t>(type);
    hdr[5] = flags;
    const std::uint16_t seq = tx_seq_++;
    write_u16_le(hdr + 6, seq);
    write_u32_le(hdr + 8, static_cast<std::uint32_t>(len));

    // Compute CRC16 over [type..length] + payload
    std::uint16_t crc = 0xFFFF;
    auto feed_crc = [&crc](const std::uint8_t* d, std::size_t n) {
        for (std::size_t i = 0; i < n; ++i) {
            crc ^= static_cast<std::uint16_t>(d[i]) << 8;
            for (int bit = 0; bit < 8; ++bit) {
                crc = (crc & 0x8000) ? static_cast<std::uint16_t>((crc << 1) ^ 0x1021)
                                     : static_cast<std::uint16_t>(crc << 1);
            }
        }
    };
    feed_crc(hdr + 4, 8);
    if (len > 0 && payload != nullptr) {
        feed_crc(payload, len);
    }
    std::uint8_t tail[2];
    write_u16_le(tail, crc);

    if (!write_all(hdr, sizeof(hdr))) return false;
    if (len > 0 && payload != nullptr && !write_all(payload, len)) return false;
    if (!write_all(tail, sizeof(tail))) return false;
    return true;
}

bool Protocol::send_state()
{
    if (state_ == nullptr) return false;
    std::uint8_t buf[19];
    buf[0] = state_->display_mode.load(std::memory_order_relaxed);
    buf[1] = state_->camera_enabled.load(std::memory_order_relaxed) ? 1 : 0;
    buf[2] = state_->camera_ok.load(std::memory_order_relaxed) ? 1 : 0;
    buf[3] = state_->servo_ok.load(std::memory_order_relaxed) ? 1 : 0;
    buf[4] = state_->board_kind.load(std::memory_order_relaxed);
    write_i16_le(buf + 5, state_->current_yaw_x10.load(std::memory_order_relaxed));
    write_i16_le(buf + 7, state_->current_pitch_x10.load(std::memory_order_relaxed));
    write_i16_le(buf + 9, state_->yaw_min_deg.load(std::memory_order_relaxed));
    write_i16_le(buf + 11, state_->yaw_max_deg.load(std::memory_order_relaxed));
    write_i16_le(buf + 13, state_->pitch_min_deg.load(std::memory_order_relaxed));
    write_i16_le(buf + 15, state_->pitch_max_deg.load(std::memory_order_relaxed));
    buf[17] = static_cast<std::uint8_t>(state_->battery_pct.load(std::memory_order_relaxed));
    std::uint8_t extra_flags = 0;
    if (state_->dance_active.load(std::memory_order_relaxed)) {
        extra_flags |= 0x01u;
    }
    if (static_cast<LedMode>(state_->led_mode.load(std::memory_order_relaxed)) == LedMode::Rainbow) {
        extra_flags |= 0x02u;
    }
    buf[18] = extra_flags;
    return send_frame(MsgType::State, buf, sizeof(buf));
}

bool Protocol::send_mode_changed(DisplayMode mode, std::uint8_t source)
{
    const std::uint8_t buf[2] = {static_cast<std::uint8_t>(mode), source};
    return send_frame(MsgType::ModeChanged, buf, sizeof(buf));
}

void Protocol::dispatch_frame(std::uint8_t type, std::uint8_t flags, std::uint16_t /*seq*/,
                              const std::uint8_t* payload, std::size_t len)
{
    const std::uint32_t now = now_ms();
    state_->last_pc_rx_ms.store(now, std::memory_order_relaxed);

    switch (static_cast<MsgType>(type)) {
    case MsgType::Ping: {
        if (len >= 4) {
            send_frame(MsgType::Pong, payload, 4);
        } else {
            std::uint8_t zero[4] = {0, 0, 0, 0};
            send_frame(MsgType::Pong, zero, 4);
        }
        break;
    }
    case MsgType::Hello: {
        send_state();
        break;
    }
    case MsgType::ServoMove: {
        if (len < 7) break;
        const std::uint8_t mode = payload[0];
        const float dyaw = static_cast<float>(read_i16_le(payload + 1)) * 0.1f;
        const float dpitch = static_cast<float>(read_i16_le(payload + 3)) * 0.1f;
        const std::uint16_t speed = read_u16_le(payload + 5);
        if (mode == 2) {
            // Home
            state_->clamp_and_set_servo_target(0.0f, 0.0f, speed, now);
        } else if (mode == 1) {
            // Absolute
            state_->clamp_and_set_servo_target(dyaw, dpitch, speed, now);
        } else {
            // Relative
            const float cur_y =
                static_cast<float>(state_->target_yaw_x10.load(std::memory_order_relaxed)) * 0.1f;
            const float cur_p =
                static_cast<float>(state_->target_pitch_x10.load(std::memory_order_relaxed)) * 0.1f;
            state_->clamp_and_set_servo_target(cur_y + dyaw, cur_p + dpitch, speed, now);
        }
        send_state();
        break;
    }
    case MsgType::ServoConfig: {
        if (len < 14) break;
        const std::int16_t y_min = read_i16_le(payload + 0);
        const std::int16_t y_max = read_i16_le(payload + 2);
        const std::int16_t p_min = read_i16_le(payload + 4);
        const std::int16_t p_max = read_i16_le(payload + 6);
        const std::uint16_t y_zero = read_u16_le(payload + 8);
        const std::uint16_t p_zero = read_u16_le(payload + 10);
        const std::uint16_t auto_home = read_u16_le(payload + 12);

        if (y_min < y_max) {
            state_->yaw_min_deg.store(y_min, std::memory_order_relaxed);
            state_->yaw_max_deg.store(y_max, std::memory_order_relaxed);
        }
        if (p_min < p_max) {
            state_->pitch_min_deg.store(p_min, std::memory_order_relaxed);
            state_->pitch_max_deg.store(p_max, std::memory_order_relaxed);
        }
        if (y_zero > 0 && y_zero < 1024) {
            state_->yaw_zero_raw.store(y_zero, std::memory_order_relaxed);
        }
        if (p_zero > 0 && p_zero < 1024) {
            state_->pitch_zero_raw.store(p_zero, std::memory_order_relaxed);
        }
        state_->auto_home_sec.store(auto_home, std::memory_order_relaxed);
        send_state();
        break;
    }
    case MsgType::SetMode: {
        if (len < 1) break;
        DisplayMode mode = DisplayMode::Face;
        if (payload[0] == 1) {
            mode = DisplayMode::Video;
        } else if (payload[0] == 2) {
            mode = DisplayMode::VideoPrivacy;
        }
        state_->request_mode(mode, /*source=*/1);
        break;
    }
    case MsgType::LipSync: {
        if (len < 2) break;
        state_->mouth_open_u8.store(payload[0], std::memory_order_relaxed);
        const std::uint8_t expr =
            (payload[1] <= static_cast<std::uint8_t>(Expression::Doubt))
                ? payload[1]
                : static_cast<std::uint8_t>(Expression::Neutral);
        state_->expression.store(expr, std::memory_order_relaxed);
        state_->last_lip_sync_ms.store(now, std::memory_order_relaxed);
        break;
    }
    case MsgType::VideoFrame: {
        if (len >= 16) {
            state_->set_video_frame(payload, len, flags, now);
        }
        break;
    }
    case MsgType::ExpressionPopup: {
        if (len < 1) break;
        const std::uint8_t expr =
            (payload[0] <= static_cast<std::uint8_t>(Expression::Doubt))
                ? payload[0]
                : static_cast<std::uint8_t>(Expression::Neutral);
        std::uint16_t dur_ms = 2600;
        if (len >= 3) {
            const std::uint16_t req = read_u16_le(payload + 1);
            if (req > 0) {
                dur_ms = static_cast<std::uint16_t>(std::clamp<int>(req, 500, 10000));
            }
        }
        state_->expression.store(expr, std::memory_order_relaxed);
        state_->expr_popup_expr.store(expr, std::memory_order_relaxed);
        state_->expr_popup_duration_ms.store(dur_ms, std::memory_order_relaxed);
        state_->expr_popup_seq.fetch_add(1, std::memory_order_release);
        break;
    }
    case MsgType::CameraCtrl: {
        if (len < 3) break;
        state_->camera_enabled.store(payload[0] != 0, std::memory_order_relaxed);
        if (payload[1] > 0 && payload[1] <= 30) {
            state_->camera_fps_max.store(payload[1], std::memory_order_relaxed);
        }
        if (payload[2] >= 10 && payload[2] <= 95) {
            state_->camera_quality.store(payload[2], std::memory_order_relaxed);
        }
        send_state();
        break;
    }
    case MsgType::Beep: {
        if (len < 4) break;
        state_->beep_freq_hz.store(read_u16_le(payload + 0), std::memory_order_relaxed);
        state_->beep_duration_ms.store(read_u16_le(payload + 2), std::memory_order_relaxed);
        state_->beep_pending.store(true, std::memory_order_release);
        break;
    }
    case MsgType::LedCtrl: {
        if (len < 2) break;
        const std::uint8_t mode =
            (payload[0] <= static_cast<std::uint8_t>(LedMode::Rainbow))
                ? payload[0]
                : static_cast<std::uint8_t>(LedMode::Off);
        state_->led_mode.store(mode, std::memory_order_relaxed);
        state_->led_brightness.store(payload[1], std::memory_order_relaxed);
        break;
    }
    case MsgType::DanceCtrl: {
        if (len < 2) break;
        const bool enable = (payload[0] != 0);
        const bool sound = (payload[1] & 0x01u) != 0;
        state_->dance_sound_enabled.store(sound, std::memory_order_relaxed);
        if (enable) {
            if (!state_->dance_active.load(std::memory_order_relaxed)) {
                state_->dance_start_ms.store(now, std::memory_order_relaxed);
            }
            state_->dance_active.store(true, std::memory_order_release);
        } else {
            state_->dance_active.store(false, std::memory_order_release);
        }
        send_state();
        break;
    }
    case MsgType::VolumeCtrl: {
        if (len < 1) break;
        const std::uint8_t vol = payload[0];
        const bool play_sample = (len >= 2) && ((payload[1] & 0x01u) != 0);
        state_->speaker_volume.store(vol, std::memory_order_relaxed);
        if (play_sample && vol > 0) {
            state_->volume_sample_pending.store(true, std::memory_order_release);
        }
        send_state();
        break;
    }
    default:
        break;
    }
}

void Protocol::rx_task_loop()
{
    enum class ParseState {
        Sync0,
        Sync1,
        Sync2,
        Sync3,
        Header,
        PayloadAndCrc,
    };

    ParseState pstate = ParseState::Sync0;
    std::uint8_t hdr[8]{};
    std::size_t hdr_pos = 0;
    std::uint32_t payload_len = 0;
    std::vector<std::uint8_t> body;
    body.reserve(32 * 1024);
    std::size_t body_pos = 0;

    std::array<std::uint8_t, 512> rx_chunk{};
    std::uint32_t next_state_heartbeat_ms = 0;

    for (;;) {
        const std::uint32_t loop_now = now_ms();

        // Flush pending asynchronous notifications (re-arm on transient USB TX timeout)
        if (state_->mode_notify_pending.exchange(false, std::memory_order_acq_rel)) {
            const auto mode =
                static_cast<DisplayMode>(state_->display_mode.load(std::memory_order_relaxed));
            const std::uint8_t src = state_->mode_changed_source.load(std::memory_order_relaxed);
            if (!send_mode_changed(mode, src)) {
                state_->mode_notify_pending.store(true, std::memory_order_release);
            }
        }
        if (state_->state_notify_pending.exchange(false, std::memory_order_acq_rel)) {
            if (!send_state()) {
                state_->state_notify_pending.store(true, std::memory_order_release);
            } else {
                next_state_heartbeat_ms = loop_now + 2000u;
            }
        } else {
            // Periodic 2s STATE heartbeat while PC is connected so mode/angles never drift
            const std::uint32_t last_rx = state_->last_pc_rx_ms.load(std::memory_order_relaxed);
            if (last_rx != 0 && (loop_now - last_rx) < 10000u && loop_now >= next_state_heartbeat_ms) {
                (void)send_state();
                next_state_heartbeat_ms = loop_now + 2000u;
            }
        }

        const int n = usb_serial_jtag_read_bytes(rx_chunk.data(), rx_chunk.size(), pdMS_TO_TICKS(15));
        if (n <= 0) {
            continue;
        }

        for (int i = 0; i < n; ++i) {
            const std::uint8_t b = rx_chunk[i];
            switch (pstate) {
            case ParseState::Sync0:
                if (b == kMagic[0]) pstate = ParseState::Sync1;
                break;
            case ParseState::Sync1:
                if (b == kMagic[1]) pstate = ParseState::Sync2;
                else pstate = (b == kMagic[0]) ? ParseState::Sync1 : ParseState::Sync0;
                break;
            case ParseState::Sync2:
                if (b == kMagic[2]) pstate = ParseState::Sync3;
                else pstate = (b == kMagic[0]) ? ParseState::Sync1 : ParseState::Sync0;
                break;
            case ParseState::Sync3:
                if (b == kMagic[3]) {
                    hdr_pos = 0;
                    pstate = ParseState::Header;
                } else {
                    pstate = (b == kMagic[0]) ? ParseState::Sync1 : ParseState::Sync0;
                }
                break;
            case ParseState::Header:
                hdr[hdr_pos++] = b;
                if (hdr_pos == sizeof(hdr)) {
                    payload_len = read_u32_le(hdr + 4);
                    if (payload_len > kMaxPayloadBytes) {
                        pstate = ParseState::Sync0;
                    } else {
                        body.resize(payload_len + 2);
                        body_pos = 0;
                        pstate = ParseState::PayloadAndCrc;
                    }
                }
                break;
            case ParseState::PayloadAndCrc:
                body[body_pos++] = b;
                if (body_pos == payload_len + 2) {
                    // Verify CRC16 over hdr[0..7] + body[0..payload_len-1]
                    std::uint16_t crc = 0xFFFF;
                    auto feed = [&crc](const std::uint8_t* d, std::size_t len) {
                        for (std::size_t k = 0; k < len; ++k) {
                            crc ^= static_cast<std::uint16_t>(d[k]) << 8;
                            for (int bit = 0; bit < 8; ++bit) {
                                crc = (crc & 0x8000) ? static_cast<std::uint16_t>((crc << 1) ^ 0x1021)
                                                     : static_cast<std::uint16_t>(crc << 1);
                            }
                        }
                    };
                    feed(hdr, sizeof(hdr));
                    if (payload_len > 0) {
                        feed(body.data(), payload_len);
                    }
                    const std::uint16_t rx_crc = read_u16_le(body.data() + payload_len);
                    if (crc == rx_crc) {
                        const std::uint8_t msg_type = hdr[0];
                        const std::uint8_t msg_flags = hdr[1];
                        const std::uint16_t seq = read_u16_le(hdr + 2);
                        dispatch_frame(msg_type, msg_flags, seq, body.data(), payload_len);
                    } else {
                        ESP_LOGW(kTag, "CRC mismatch (got=0x%04X exp=0x%04X)", rx_crc, crc);
                    }
                    pstate = ParseState::Sync0;
                }
                break;
            }
        }
    }
}

} // namespace telepresence
