#include "scs_servo.hpp"

#include <M5Unified.h>
#include <array>
#include <cmath>
#include <cstring>
#include <driver/uart.h>
#include <esp_log.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

namespace telepresence {

namespace {

constexpr const char* kTag = "scs_servo";

constexpr std::uint8_t kYawId = 1;
constexpr std::uint8_t kPitchId = 2;

constexpr std::uint8_t kInstPing = 0x01;
constexpr std::uint8_t kInstRead = 0x02;
constexpr std::uint8_t kInstWrite = 0x03;

constexpr std::uint8_t kRegTorqueEnable = 0x28;
constexpr std::uint8_t kRegGoalPosition = 0x2A;
constexpr std::uint8_t kRegPresentPosition = 0x38;

constexpr std::size_t kRxBufBytes = 256;
constexpr std::uint32_t kUartTimeoutMs = 20;
constexpr TickType_t kLoopPeriodTicks = pdMS_TO_TICKS(20);

constexpr float kDegPerStep = 0.3125f;
constexpr float kDegPerSpeedUnit = 0.15f;
constexpr std::uint32_t kMinHoldMs = 150;
constexpr std::uint32_t kSettleMarginMs = 180;
constexpr std::uint32_t kInitialMoveMs = 1200;

std::uint32_t now_ms()
{
    return static_cast<std::uint32_t>(esp_timer_get_time() / 1000ULL);
}

std::uint16_t deg_to_raw(float deg, std::uint16_t zero)
{
    const float r = deg * 16.0f / 5.0f + static_cast<float>(zero);
    if (r < 0.0f) return 0;
    if (r > 1023.0f) return 1023;
    return static_cast<std::uint16_t>(std::lround(r));
}

class ScsBus {
public:
    bool init(const ServoBusConfig& cfg)
    {
        uart_config_t ucfg = {};
        ucfg.baud_rate = static_cast<int>(cfg.baud);
        ucfg.data_bits = UART_DATA_8_BITS;
        ucfg.parity = UART_PARITY_DISABLE;
        ucfg.stop_bits = UART_STOP_BITS_1;
        ucfg.flow_ctrl = UART_HW_FLOWCTRL_DISABLE;
        ucfg.source_clk = UART_SCLK_DEFAULT;

        if (uart_driver_install(cfg.uart, kRxBufBytes, 0, 0, nullptr, 0) != ESP_OK) {
            return false;
        }
        if (uart_param_config(cfg.uart, &ucfg) != ESP_OK) {
            uart_driver_delete(cfg.uart);
            return false;
        }
        if (uart_set_pin(cfg.uart, cfg.tx, cfg.rx, UART_PIN_NO_CHANGE, UART_PIN_NO_CHANGE) != ESP_OK) {
            uart_driver_delete(cfg.uart);
            return false;
        }
        uart_ = cfg.uart;
        echo_cancel_ = cfg.echo_cancel;
        return true;
    }

    bool transact(std::uint8_t id, std::uint8_t inst, const std::uint8_t* params, std::size_t plen,
                  std::uint8_t* rx_out = nullptr, std::size_t rx_cap = 0,
                  std::size_t* rx_len = nullptr)
    {
        if (plen > 24) return false;
        std::array<std::uint8_t, 32> tx{};
        tx[0] = 0xFF;
        tx[1] = 0xFF;
        tx[2] = id;
        tx[3] = static_cast<std::uint8_t>(plen + 2);
        tx[4] = inst;
        if (plen > 0 && params != nullptr) {
            std::memcpy(tx.data() + 5, params, plen);
        }
        std::uint32_t sum = tx[2] + tx[3] + tx[4];
        for (std::size_t i = 0; i < plen; ++i) sum += tx[5 + i];
        tx[5 + plen] = static_cast<std::uint8_t>(~sum);

        const std::size_t total = 6 + plen;
        uart_flush_input(uart_);
        if (uart_write_bytes(uart_, tx.data(), total) != static_cast<int>(total)) {
            return false;
        }
        if (uart_wait_tx_done(uart_, pdMS_TO_TICKS(kUartTimeoutMs)) != ESP_OK) {
            return false;
        }

        const TickType_t ticks = pdMS_TO_TICKS(kUartTimeoutMs);
        if (echo_cancel_) {
            std::array<std::uint8_t, 32> echo{};
            if (uart_read_bytes(uart_, echo.data(), total, ticks) != static_cast<int>(total)) {
                return false;
            }
        }

        std::array<std::uint8_t, 4> hdr{};
        if (uart_read_bytes(uart_, hdr.data(), 4, ticks) != 4) return false;
        if (hdr[0] != 0xFF || hdr[1] != 0xFF || hdr[2] != id || hdr[3] < 2) return false;

        const std::size_t data_len = hdr[3] - 2;
        std::uint8_t err_byte = 0;
        if (uart_read_bytes(uart_, &err_byte, 1, ticks) != 1) return false;

        std::array<std::uint8_t, 16> scratch{};
        if (data_len > scratch.size()) return false;
        if (data_len > 0) {
            if (uart_read_bytes(uart_, scratch.data(), data_len, ticks) != static_cast<int>(data_len)) {
                return false;
            }
        }
        std::uint8_t cks = 0;
        if (uart_read_bytes(uart_, &cks, 1, ticks) != 1) return false;

        std::uint32_t rsum = static_cast<std::uint32_t>(hdr[2]) + hdr[3] + err_byte;
        for (std::size_t i = 0; i < data_len; ++i) rsum += scratch[i];
        if (static_cast<std::uint8_t>(~rsum) != cks) return false;
        if ((err_byte & 0x7F) != 0) return false;

        if (rx_out != nullptr && rx_cap >= data_len && data_len > 0) {
            std::memcpy(rx_out, scratch.data(), data_len);
        }
        if (rx_len != nullptr) *rx_len = data_len;
        return true;
    }

    bool ping(std::uint8_t id) { return transact(id, kInstPing, nullptr, 0); }

    bool enable_torque(std::uint8_t id, bool on)
    {
        const std::uint8_t p[2] = {kRegTorqueEnable, static_cast<std::uint8_t>(on ? 1 : 0)};
        return transact(id, kInstWrite, p, sizeof(p));
    }

    bool write_goal(std::uint8_t id, std::uint16_t raw, std::uint16_t time_ms, std::uint16_t speed)
    {
        // SCS0009 uses big-endian multi-byte registers
        const std::uint8_t p[7] = {
            kRegGoalPosition,
            static_cast<std::uint8_t>((raw >> 8) & 0xFF),
            static_cast<std::uint8_t>(raw & 0xFF),
            static_cast<std::uint8_t>((time_ms >> 8) & 0xFF),
            static_cast<std::uint8_t>(time_ms & 0xFF),
            static_cast<std::uint8_t>((speed >> 8) & 0xFF),
            static_cast<std::uint8_t>(speed & 0xFF),
        };
        return transact(id, kInstWrite, p, sizeof(p));
    }

private:
    uart_port_t uart_ = UART_NUM_1;
    bool echo_cancel_ = false;
};

std::uint32_t estimate_move_ms(std::uint16_t from, std::uint16_t to, std::uint16_t speed)
{
    const int delta = (from > to) ? (from - to) : (to - from);
    const float dps = static_cast<float>(speed) * kDegPerSpeedUnit;
    if (dps <= 1.0f) return kMinHoldMs;
    const std::uint32_t ms = static_cast<std::uint32_t>(delta * kDegPerStep / dps * 1000.0f);
    return ms < kMinHoldMs ? kMinHoldMs : ms;
}

void servo_task_entry(void* arg)
{
    auto& args = *static_cast<ServoTaskArgs*>(arg);
    SharedState* st = args.state;

    ScsBus bus;
    if (!bus.init(args.bus_cfg)) {
        ESP_LOGE(kTag, "UART init failed");
        vTaskDelete(nullptr);
        return;
    }

    // Wait for M5Base servo power rail (PY32 Pin 0) to stabilize (~200ms per spec)
    vTaskDelay(pdMS_TO_TICKS(250));

    bool yaw_ok = false;
    bool pitch_ok = false;
    auto probe_missing = [&](bool log_result) {
        const bool prev_yaw = yaw_ok;
        const bool prev_pitch = pitch_ok;
        if (!yaw_ok) yaw_ok = bus.ping(kYawId);
        if (!pitch_ok) pitch_ok = bus.ping(kPitchId);
        const bool any_now = yaw_ok || pitch_ok;
        const bool prev_any = prev_yaw || prev_pitch;
        st->servo_ok.store(any_now, std::memory_order_relaxed);
        if (any_now != prev_any || yaw_ok != prev_yaw || pitch_ok != prev_pitch) {
            st->state_notify_pending.store(true, std::memory_order_release);
            log_result = true;
        }
        if (log_result) {
            ESP_LOGI(kTag, "SCS0009 probe: yaw(id=1)=%s pitch(id=2)=%s",
                     yaw_ok ? "OK" : "FAIL", pitch_ok ? "OK" : "FAIL");
        }
    };

    for (int i = 0; i < 6; ++i) {
        probe_missing(false);
        if (yaw_ok && pitch_ok) break;
        vTaskDelay(pdMS_TO_TICKS(100));
    }
    probe_missing(true);

    std::uint16_t last_yaw_raw = 0xFFFF;
    std::uint16_t last_pitch_raw = 0xFFFF;
    bool torque_on = false;
    std::uint32_t release_at_ms = 0;
    bool prev_dance = false;
    std::uint32_t next_reprobe_ms = now_ms() + 2000u;
    std::uint32_t last_seen_cmd_ms = st->last_servo_cmd_ms.load(std::memory_order_relaxed);
    std::uint8_t yaw_fail_streak = 0;
    std::uint8_t pitch_fail_streak = 0;

    // 138 BPM (217ms per eighth-note) 16-beat (32-step) Dopagaki Dance choreography
    // Well within configured Yaw [-75..+75] and Pitch [-10..+90] limits.
    struct DancePose {
        float yaw;
        float pitch;
    };
    static constexpr std::array<DancePose, 32> kDanceChoreo = {{
        // Bar 1: wide left-right swings (-45 <-> +45) + punchy beat head-nods (+5 <-> +32)
        {-45.0f, 32.0f}, {-45.0f,  5.0f}, { 45.0f, 32.0f}, { 45.0f,  5.0f},
        {-45.0f, 32.0f}, {-45.0f,  5.0f}, { 45.0f, 32.0f}, { 45.0f,  5.0f},
        // Bar 2: double-time bounce + diagonal whips
        {-50.0f, 40.0f}, {-25.0f, 12.0f}, { 50.0f, 10.0f}, { 25.0f, 38.0f},
        {-35.0f, 45.0f}, {-15.0f, 10.0f}, { 35.0f,  5.0f}, {  0.0f, 35.0f},
        // Bar 3: dramatic look-up head-bang (+5 <-> +55) with rhythmic yaw shimmy (+-30)
        {-30.0f, 55.0f}, {-15.0f,  5.0f}, { 30.0f, 55.0f}, { 15.0f,  5.0f},
        {-30.0f, 55.0f}, {-30.0f,  8.0f}, { 30.0f, 55.0f}, {  0.0f, 10.0f},
        // Bar 4: full wide rave sweep (-55 -> 0 -> +55 -> 0) with fast nods (+10 <-> +38)
        {-55.0f, 38.0f}, {-30.0f, 10.0f}, {  0.0f, 38.0f}, { 30.0f, 10.0f},
        { 55.0f, 38.0f}, { 30.0f, 10.0f}, {  0.0f, 38.0f}, {  0.0f, 10.0f},
    }};
    constexpr std::uint32_t kDanceEighthMs = 217;
    constexpr std::uint16_t kDanceSpeed = 720;

    TickType_t last_wake = xTaskGetTickCount();
    for (;;) {
        const std::uint32_t now = now_ms();
        const bool dance_now = st->dance_active.load(std::memory_order_acquire);
        const std::uint32_t cur_cmd_ms = st->last_servo_cmd_ms.load(std::memory_order_relaxed);
        const bool new_pc_cmd = (cur_cmd_ms != last_seen_cmd_ms);
        last_seen_cmd_ms = cur_cmd_ms;

        // Force fresh torque enable + goal transmission when entering dance mode
        if (!prev_dance && dance_now) {
            torque_on = false;
            last_yaw_raw = 0xFFFF;
            last_pitch_raw = 0xFFFF;
        }
        // Return smoothly to Home (0, 0) as soon as dance turns OFF
        if (prev_dance && !dance_now) {
            st->clamp_and_set_servo_target(0.0f, 0.0f, 220, now);
        }
        const bool dance_started = (!prev_dance && dance_now);
        prev_dance = dance_now;

        // Dynamically re-probe missing servos (e.g. after power switch ON, low-voltage
        // recovery, or PY32 Pin 0 restore) so servo_ok never stays stuck false.
        if ((!yaw_ok || !pitch_ok) && (dance_started || new_pc_cmd || now >= next_reprobe_ms)) {
            probe_missing(false);
            if (yaw_ok || pitch_ok) {
                torque_on = false;
                last_yaw_raw = 0xFFFF;
                last_pitch_raw = 0xFFFF;
            }
            next_reprobe_ms = now + 2000u;
        }

        // Auto-return to home failsafe if configured (paused while dancing)
        const std::uint16_t auto_home = st->auto_home_sec.load(std::memory_order_relaxed);
        if (!dance_now && auto_home > 0) {
            const std::uint32_t last_cmd = st->last_servo_cmd_ms.load(std::memory_order_relaxed);
            const std::int16_t ty = st->target_yaw_x10.load(std::memory_order_relaxed);
            const std::int16_t tp = st->target_pitch_x10.load(std::memory_order_relaxed);
            if ((ty != 0 || tp != 0) && (now - last_cmd) > static_cast<std::uint32_t>(auto_home) * 1000u) {
                st->clamp_and_set_servo_target(0.0f, 0.0f, 160, now);
            }
        }

        // Compute clamped target degrees (dance choreography or PC target)
        float yaw_deg = 0.0f;
        float pitch_deg = 0.0f;
        std::uint16_t speed = st->servo_speed.load(std::memory_order_relaxed);
        if (dance_now) {
            const std::uint32_t start_ms = st->dance_start_ms.load(std::memory_order_relaxed);
            const std::uint32_t elapsed = (now >= start_ms) ? (now - start_ms) : 0u;
            const std::size_t step = (elapsed / kDanceEighthMs) % kDanceChoreo.size();
            yaw_deg = kDanceChoreo[step].yaw;
            pitch_deg = kDanceChoreo[step].pitch;
            speed = kDanceSpeed;
        } else {
            yaw_deg = static_cast<float>(st->target_yaw_x10.load(std::memory_order_relaxed)) * 0.1f;
            pitch_deg = static_cast<float>(st->target_pitch_x10.load(std::memory_order_relaxed)) * 0.1f;
        }

        const float y_min = static_cast<float>(st->yaw_min_deg.load(std::memory_order_relaxed));
        const float y_max = static_cast<float>(st->yaw_max_deg.load(std::memory_order_relaxed));
        const float p_min = static_cast<float>(st->pitch_min_deg.load(std::memory_order_relaxed));
        const float p_max = static_cast<float>(st->pitch_max_deg.load(std::memory_order_relaxed));
        if (yaw_deg < y_min) yaw_deg = y_min;
        if (yaw_deg > y_max) yaw_deg = y_max;
        if (pitch_deg < p_min) pitch_deg = p_min;
        if (pitch_deg > p_max) pitch_deg = p_max;

        st->current_yaw_x10.store(static_cast<std::int16_t>(yaw_deg * 10.0f), std::memory_order_relaxed);
        st->current_pitch_x10.store(static_cast<std::int16_t>(pitch_deg * 10.0f), std::memory_order_relaxed);

        if (!yaw_ok && !pitch_ok) {
            vTaskDelayUntil(&last_wake, kLoopPeriodTicks);
            continue;
        }

        // Avoid power rail transient during normal confirmation beep (bypass during dance chiptune)
        if (!dance_now && M5.Speaker.isPlaying()) {
            vTaskDelayUntil(&last_wake, kLoopPeriodTicks);
            continue;
        }

        const std::uint16_t yaw_raw =
            deg_to_raw(yaw_deg, st->yaw_zero_raw.load(std::memory_order_relaxed));
        const std::uint16_t pitch_raw =
            deg_to_raw(pitch_deg, st->pitch_zero_raw.load(std::memory_order_relaxed));

        if (yaw_raw != last_yaw_raw || pitch_raw != last_pitch_raw) {
            if (!torque_on) {
                if (yaw_ok) (void)bus.enable_torque(kYawId, true);
                if (pitch_ok) (void)bus.enable_torque(kPitchId, true);
                torque_on = true;
            }
            std::uint32_t mv = kMinHoldMs;
            if (yaw_ok && yaw_raw != last_yaw_raw) {
                const std::uint32_t t =
                    (last_yaw_raw == 0xFFFF) ? kInitialMoveMs : estimate_move_ms(last_yaw_raw, yaw_raw, speed);
                if (t > mv) mv = t;
                if (bus.write_goal(kYawId, yaw_raw, 0, speed)) {
                    last_yaw_raw = yaw_raw;
                    yaw_fail_streak = 0;
                } else {
                    torque_on = false;
                    if (++yaw_fail_streak >= 5u) {
                        ESP_LOGW(kTag, "SCS0009 yaw(id=1) lost response -> will re-probe");
                        yaw_ok = false;
                        yaw_fail_streak = 0;
                        st->servo_ok.store(yaw_ok || pitch_ok, std::memory_order_relaxed);
                        st->state_notify_pending.store(true, std::memory_order_release);
                    }
                }
            }
            if (pitch_ok && pitch_raw != last_pitch_raw) {
                const std::uint32_t t =
                    (last_pitch_raw == 0xFFFF) ? kInitialMoveMs : estimate_move_ms(last_pitch_raw, pitch_raw, speed);
                if (t > mv) mv = t;
                if (bus.write_goal(kPitchId, pitch_raw, 0, speed)) {
                    last_pitch_raw = pitch_raw;
                    pitch_fail_streak = 0;
                } else {
                    torque_on = false;
                    if (++pitch_fail_streak >= 5u) {
                        ESP_LOGW(kTag, "SCS0009 pitch(id=2) lost response -> will re-probe");
                        pitch_ok = false;
                        pitch_fail_streak = 0;
                        st->servo_ok.store(yaw_ok || pitch_ok, std::memory_order_relaxed);
                        st->state_notify_pending.store(true, std::memory_order_release);
                    }
                }
            }
            release_at_ms = now + mv + kSettleMarginMs;
        } else if (!dance_now && torque_on && static_cast<std::int32_t>(now - release_at_ms) >= 0) {
            // Release torque once settled to eliminate idle servo buzz near microphones
            // (kept engaged during dance so choreography stays snappy)
            if (yaw_ok) (void)bus.enable_torque(kYawId, false);
            if (pitch_ok) (void)bus.enable_torque(kPitchId, false);
            torque_on = false;
        }

        vTaskDelayUntil(&last_wake, kLoopPeriodTicks);
    }
}

} // namespace

void start_servo_task(ServoTaskArgs* args)
{
    xTaskCreatePinnedToCore(servo_task_entry, "servo", 4096, args, 4, nullptr, 0);
}

} // namespace telepresence
