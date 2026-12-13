#include "display_task.hpp"

#include <M5Unified.h>
#include <algorithm>
#include <cstdio>
#include <esp_log.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <vector>

#include "avatar_renderer.hpp"

namespace telepresence {

namespace {

constexpr const char* kTag = "display";
constexpr int kScreenW = 320;
constexpr int kScreenH = 240;
constexpr TickType_t kFramePeriodTicks = pdMS_TO_TICKS(33); // ~30 fps

// Touch long-press thresholds (requirements: 1.0 - 1.5s)
constexpr std::uint32_t kLongPressVisualDelayMs = 150;
constexpr std::uint32_t kLongPressTriggerMs = 1200;
constexpr std::uint32_t kToastDurationMs = 1600;
constexpr std::uint32_t kVideoStaleMs = 3500;
constexpr std::uint32_t kLipSyncTimeoutMs = 400;

std::uint32_t now_ms()
{
    return static_cast<std::uint32_t>(esp_timer_get_time() / 1000ULL);
}

void draw_long_press_bar(M5Canvas& canvas, float progress, DisplayMode next_mode)
{
    progress = std::clamp(progress, 0.0f, 1.0f);
    constexpr int x = 24;
    constexpr int y = 194;
    constexpr int w = kScreenW - 48;
    constexpr int h = 34;

    const std::uint16_t panel_bg = canvas.color565(20, 24, 34);
    const std::uint16_t border = canvas.color565(120, 190, 255);
    const std::uint16_t bar_bg = canvas.color565(48, 56, 72);
    const std::uint16_t bar_fill = (next_mode == DisplayMode::Video)
                                       ? canvas.color565(70, 200, 255)
                                       : canvas.color565(80, 230, 140);
    const std::uint16_t white = canvas.color565(245, 245, 245);

    canvas.fillRoundRect(x, y, w, h, 8, panel_bg);
    canvas.drawRoundRect(x, y, w, h, 8, border);

    const char* label =
        (next_mode == DisplayMode::Video) ? "Hold -> VIDEO MODE" : "Hold -> FACE MODE";
    canvas.setTextDatum(lgfx::textdatum_t::top_center);
    canvas.setTextColor(white);
    canvas.setTextSize(1);
    canvas.drawString(label, kScreenW / 2, y + 4);

    constexpr int bx = x + 10;
    constexpr int by = y + 18;
    constexpr int bw = w - 20;
    constexpr int bh = 10;
    canvas.fillRoundRect(bx, by, bw, bh, 4, bar_bg);
    const int fill_w = static_cast<int>(bw * progress);
    if (fill_w > 2) {
        canvas.fillRoundRect(bx, by, fill_w, bh, 4, bar_fill);
    }
}

void draw_mode_toast(M5Canvas& canvas, DisplayMode mode)
{
    constexpr int w = 224;
    constexpr int h = 44;
    constexpr int x = (kScreenW - w) / 2;
    constexpr int y = 16;

    const std::uint16_t bg = canvas.color565(18, 22, 30);
    const std::uint16_t accent = (mode == DisplayMode::Video)
                                     ? canvas.color565(70, 200, 255)
                                     : canvas.color565(80, 230, 140);

    canvas.fillRoundRect(x, y, w, h, 10, bg);
    canvas.drawRoundRect(x, y, w, h, 10, accent);

    canvas.setTextDatum(lgfx::textdatum_t::middle_center);
    canvas.setTextColor(accent);
    canvas.setTextSize(2);
    const char* title = (mode == DisplayMode::Video) ? "VIDEO MODE" : "FACE MODE";
    canvas.drawString(title, kScreenW / 2, y + h / 2);
}

void draw_video_waiting(M5Canvas& canvas, bool usb_connected, float yaw_deg, float pitch_deg)
{
    const std::uint16_t bg = canvas.color565(14, 18, 28);
    const std::uint16_t card = canvas.color565(26, 32, 48);
    const std::uint16_t accent = canvas.color565(70, 190, 255);
    const std::uint16_t text = canvas.color565(235, 240, 248);
    const std::uint16_t muted = canvas.color565(150, 165, 185);

    canvas.fillScreen(bg);
    canvas.fillRoundRect(18, 24, kScreenW - 36, kScreenH - 48, 12, card);
    canvas.drawRoundRect(18, 24, kScreenW - 36, kScreenH - 48, 12, accent);

    canvas.setTextDatum(lgfx::textdatum_t::middle_center);
    canvas.setTextColor(accent);
    canvas.setTextSize(2);
    canvas.drawString("VIDEO MODE", kScreenW / 2, 68);

    canvas.setTextColor(text);
    canvas.setTextSize(1);
    canvas.drawString(usb_connected ? "Waiting for remote video..." : "Connect USB to PC",
                      kScreenW / 2, 108);

    char angle_buf[48];
    std::snprintf(angle_buf, sizeof(angle_buf), "Yaw: %+.1f deg   Pitch: %+.1f deg",
                  static_cast<double>(yaw_deg), static_cast<double>(pitch_deg));
    canvas.setTextColor(muted);
    canvas.drawString(angle_buf, kScreenW / 2, 144);
    canvas.drawString("Long press 1.2s -> Face Mode", kScreenW / 2, 178);
}

void display_task_entry(void* arg)
{
    auto& args = *static_cast<DisplayTaskArgs*>(arg);
    SharedState* st = args.state;
    BoardHal* board = args.board;

    M5Canvas canvas(&M5.Display);
    canvas.setPsram(true);
    canvas.setColorDepth(16);
    if (!canvas.createSprite(kScreenW, kScreenH)) {
        ESP_LOGE(kTag, "Failed to create 320x240 PSRAM sprite");
        vTaskDelete(nullptr);
        return;
    }

    // Separate frame canvas for holding the latest decoded remote JPEG
    // so overlays (long-press bar / toast) composite cleanly without tearing.
    M5Canvas video_canvas(&M5.Display);
    video_canvas.setPsram(true);
    video_canvas.setColorDepth(16);
    const bool has_video_canvas = video_canvas.createSprite(kScreenW, kScreenH);
    if (has_video_canvas) {
        video_canvas.fillScreen(TFT_BLACK);
    }

    AvatarRenderer avatar;
    std::vector<std::uint8_t> jpg_buf;
    std::uint32_t last_video_seq = 0;
    bool has_decoded_video = false;

    // Touch long-press tracking
    bool touch_active = false;
    bool long_press_triggered = false;
    std::uint32_t touch_start_ms = 0;

    // Mode switch toast
    std::uint32_t toast_until_ms = 0;
    DisplayMode toast_mode = DisplayMode::Face;

    // Periodic battery refresh
    std::uint32_t next_battery_ms = 0;

    // Non-blocking 2-tone confirmation chime state
    std::uint32_t chime_step2_ms = 0;
    std::uint16_t chime_step2_freq = 0;

    for (;;) {
        const std::uint32_t now = now_ms();

        // Poll M5 touch & buttons (uses m5::In_I2C safely — camera SCCB is idle)
        M5.update();

        // Update battery every 5s
        if (board != nullptr && now >= next_battery_ms) {
            st->battery_pct.store(board->read_battery_pct(), std::memory_order_relaxed);
            next_battery_ms = now + 5000;
        }

        // Play pending second chime tone if scheduled
        if (chime_step2_ms != 0 && now >= chime_step2_ms) {
            M5.Speaker.tone(static_cast<float>(chime_step2_freq), 90);
            chime_step2_ms = 0;
        }

        // Handle PC-requested beep
        if (st->beep_pending.exchange(false, std::memory_order_acq_rel)) {
            const std::uint16_t f = st->beep_freq_hz.load(std::memory_order_relaxed);
            const std::uint16_t d = st->beep_duration_ms.load(std::memory_order_relaxed);
            if (f >= 100 && f <= 8000 && d >= 10 && d <= 2000) {
                M5.Speaker.tone(static_cast<float>(f), d);
            }
        }

        // Touch long-press detection for Face <-> Video mode switch
        const auto td = M5.Touch.getDetail();
        const bool pressed = td.isPressed();
        float hold_progress = 0.0f;
        bool show_hold_bar = false;

        if (pressed) {
            if (!touch_active) {
                touch_active = true;
                long_press_triggered = false;
                touch_start_ms = now;
            } else if (!long_press_triggered) {
                const std::uint32_t held_ms = now - touch_start_ms;
                if (held_ms >= kLongPressTriggerMs) {
                    long_press_triggered = true;
                    const auto cur =
                        static_cast<DisplayMode>(st->display_mode.load(std::memory_order_relaxed));
                    const DisplayMode next =
                        (cur == DisplayMode::Face) ? DisplayMode::Video : DisplayMode::Face;
                    st->request_mode(next, /*source=*/0);
                } else if (held_ms >= kLongPressVisualDelayMs) {
                    show_hold_bar = true;
                    hold_progress = static_cast<float>(held_ms - kLongPressVisualDelayMs) /
                                    static_cast<float>(kLongPressTriggerMs - kLongPressVisualDelayMs);
                }
            }
        } else {
            touch_active = false;
            long_press_triggered = false;
        }

        // Trigger confirmation toast & chime on any mode change (touch or PC)
        if (st->mode_toast_pending.exchange(false, std::memory_order_acq_rel)) {
            toast_mode = static_cast<DisplayMode>(st->display_mode.load(std::memory_order_relaxed));
            toast_until_ms = now + kToastDurationMs;
            if (toast_mode == DisplayMode::Video) {
                M5.Speaker.tone(660.0f, 80);
                chime_step2_freq = 880;
                chime_step2_ms = now + 95;
            } else {
                M5.Speaker.tone(880.0f, 80);
                chime_step2_freq = 660;
                chime_step2_ms = now + 95;
            }
        }

        const auto mode = static_cast<DisplayMode>(st->display_mode.load(std::memory_order_relaxed));
        const std::uint32_t last_rx = st->last_pc_rx_ms.load(std::memory_order_relaxed);
        const bool usb_connected = (last_rx != 0) && ((now - last_rx) < 10000u);

        const float yaw_deg =
            static_cast<float>(st->current_yaw_x10.load(std::memory_order_relaxed)) * 0.1f;
        const float pitch_deg =
            static_cast<float>(st->current_pitch_x10.load(std::memory_order_relaxed)) * 0.1f;

        if (mode == DisplayMode::Face) {
            const std::uint32_t last_lip = st->last_lip_sync_ms.load(std::memory_order_relaxed);
            float mouth_open = 0.0f;
            if (last_lip != 0 && (now - last_lip) < kLipSyncTimeoutMs) {
                mouth_open =
                    static_cast<float>(st->mouth_open_u8.load(std::memory_order_relaxed)) / 255.0f;
            }
            const auto expr =
                static_cast<Expression>(st->expression.load(std::memory_order_relaxed));
            // Map head orientation softly to eye gaze
            const float gaze_x = std::clamp(yaw_deg / 40.0f, -1.0f, 1.0f);
            const float gaze_y = std::clamp(-pitch_deg / 25.0f, -1.0f, 1.0f);

            avatar.render(canvas, now, mouth_open, expr, gaze_x, gaze_y, usb_connected);
        } else {
            std::uint32_t video_ts = 0;
            if (st->copy_video_frame(jpg_buf, last_video_seq, video_ts)) {
                if (has_video_canvas) {
                    video_canvas.fillScreen(TFT_BLACK);
                    video_canvas.drawJpg(jpg_buf.data(), jpg_buf.size(), 0, 0, kScreenW, kScreenH,
                                         0, 0, 0, 0, lgfx::datum_t::middle_center);
                    has_decoded_video = true;
                }
            }

            const bool video_fresh =
                has_decoded_video && video_ts != 0 && ((now - video_ts) < kVideoStaleMs);
            if (video_fresh && has_video_canvas) {
                video_canvas.pushSprite(&canvas, 0, 0);
            } else {
                draw_video_waiting(canvas, usb_connected, yaw_deg, pitch_deg);
            }
        }

        // Overlays (composited on PSRAM sprite -> completely flicker-free)
        if (now < toast_until_ms) {
            draw_mode_toast(canvas, toast_mode);
        }
        if (show_hold_bar) {
            const DisplayMode next =
                (mode == DisplayMode::Face) ? DisplayMode::Video : DisplayMode::Face;
            draw_long_press_bar(canvas, hold_progress, next);
        }

        canvas.pushSprite(0, 0);
        vTaskDelay(kFramePeriodTicks);
    }
}

} // namespace

void start_display_task(DisplayTaskArgs* args)
{
    xTaskCreatePinnedToCore(display_task_entry, "display", 8192, args, 5, nullptr, 1);
}

} // namespace telepresence
