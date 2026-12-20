#include "display_task.hpp"

#include <M5Unified.h>
#include <algorithm>
#include <array>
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

constexpr std::uint32_t kToastDurationMs = 1600;
constexpr std::uint32_t kVideoStaleMs = 3500;
constexpr std::uint32_t kLipSyncTimeoutMs = 400;
constexpr std::uint32_t kLedRainbowPeriodMs = 45; // ~22 Hz smooth flowing rainbow
constexpr std::uint32_t kDanceLedPeriodMs = 50;   // ~20 Hz dance strobe (friendly to PY32/I2C)
constexpr std::uint32_t kDanceBeatMs = 435;       // 138 BPM
constexpr std::uint32_t kDanceEighthMs = 217;     // Eighth-note step (~138 BPM)
constexpr std::uint32_t kDanceUsbTimeoutMs = 5000;// Auto-stop dance if PC USB link drops

// Original 138 BPM 8-bar (64 eighth-note, ~13.9s) Chinese-pentatonic Eurobeat rave chiptune.
// Interleaves punchy low octave-3/4 bass pings with soaring A-minor/C-major pentatonic synth leads.
struct DanceNote {
    std::uint16_t freq_hz;
    std::uint16_t dur_ms;
};
constexpr std::array<DanceNote, 64> kDanceMelody = {{
    // Bars 1-2: Bouncy syncopated Chinese-festival synth hook (4th/5th leaps)
    { 659, 150}, { 880, 150}, {1047, 180}, { 880, 125}, { 784, 150}, { 659, 150}, { 587, 170}, { 659, 130},
    { 784, 150}, { 880, 150}, {1175, 185}, {1047, 130}, { 880, 150}, { 784, 140}, { 659, 180}, {   0,   0},
    // Bars 3-4: Uplifting soaring high-octave chorus phrase
    { 880, 150}, {1047, 150}, {1175, 150}, {1319, 185}, {1175, 140}, {1047, 140}, { 880, 175}, {1047, 130},
    {1175, 150}, {1319, 150}, {1568, 185}, {1319, 140}, {1175, 140}, {1047, 140}, { 880, 185}, {   0,   0},
    // Bars 5-6: High-energy alternating low-bass-hit + high-lead Eurobeat rave riff
    { 220, 115}, { 880, 150}, { 330, 115}, {1047, 150}, { 392, 115}, {1175, 165}, { 294, 115}, {1047, 145},
    { 262, 115}, {1319, 165}, { 392, 115}, {1175, 145}, { 330, 115}, {1047, 150}, { 392, 115}, { 880, 165},
    // Bars 7-8: Driving pentatonic turnaround climb back into Bar 1
    { 294, 115}, { 880, 145}, {1047, 145}, {1175, 160}, { 330, 115}, { 784, 145}, { 880, 145}, {1047, 160},
    {1175, 140}, {1047, 140}, {1175, 140}, {1319, 155}, {1568, 175}, {1319, 135}, {1760, 185}, {   0,   0},
}};

void hsv_to_rgb(float hue_deg, std::uint8_t brightness, std::uint8_t& out_r, std::uint8_t& out_g,
                std::uint8_t& out_b) noexcept
{
    while (hue_deg < 0.0f) hue_deg += 360.0f;
    while (hue_deg >= 360.0f) hue_deg -= 360.0f;
    const float sector = hue_deg / 60.0f;
    const int idx = static_cast<int>(sector) % 6;
    const float frac = sector - static_cast<float>(idx);
    const float v = static_cast<float>(brightness);
    const std::uint8_t hi = static_cast<std::uint8_t>(v);
    const std::uint8_t rise = static_cast<std::uint8_t>(v * frac);
    const std::uint8_t fall = static_cast<std::uint8_t>(v * (1.0f - frac));
    switch (idx) {
    case 0: out_r = hi; out_g = rise; out_b = 0; break;
    case 1: out_r = fall; out_g = hi; out_b = 0; break;
    case 2: out_r = 0; out_g = hi; out_b = rise; break;
    case 3: out_r = 0; out_g = fall; out_b = hi; break;
    case 4: out_r = rise; out_g = 0; out_b = hi; break;
    default: out_r = hi; out_g = 0; out_b = fall; break;
    }
}

struct Rect {
    int x;
    int y;
    int w;
    int h;

    bool contains(int px, int py) const noexcept
    {
        return px >= x && px < (x + w) && py >= y && py < (y + h);
    }
};

// Generous outer margins (top 56px, bottom 56px, left/right 24px, center gap 16px)
// so tapping outside either button to dismiss the overlay is effortless.
constexpr Rect kBtnLeft{24, 56, 128, 128};
constexpr Rect kBtnRight{168, 56, 128, 128};

std::uint32_t now_ms()
{
    return static_cast<std::uint32_t>(esp_timer_get_time() / 1000ULL);
}

std::array<DisplayMode, 2> other_modes(DisplayMode current) noexcept
{
    switch (current) {
    case DisplayMode::Face:
        return {DisplayMode::Video, DisplayMode::VideoPrivacy};
    case DisplayMode::Video:
        return {DisplayMode::Face, DisplayMode::VideoPrivacy};
    case DisplayMode::VideoPrivacy:
        return {DisplayMode::Face, DisplayMode::Video};
    }
    return {DisplayMode::Video, DisplayMode::VideoPrivacy};
}

int hit_test_menu_button(int x, int y) noexcept
{
    if (kBtnLeft.contains(x, y)) return 0;
    if (kBtnRight.contains(x, y)) return 1;
    return -1;
}

std::uint16_t mode_accent_color(M5Canvas& canvas, DisplayMode mode)
{
    switch (mode) {
    case DisplayMode::Face:
        return canvas.color565(80, 230, 140);
    case DisplayMode::Video:
        return canvas.color565(70, 200, 255);
    case DisplayMode::VideoPrivacy:
        return canvas.color565(190, 140, 255);
    }
    return canvas.color565(80, 230, 140);
}

const char* mode_title_ja(DisplayMode mode) noexcept
{
    switch (mode) {
    case DisplayMode::Face:
        return "顔モード";
    case DisplayMode::Video:
        return "映像モード";
    case DisplayMode::VideoPrivacy:
        return "プライバシー";
    }
    return "顔モード";
}

const char* mode_toast_ja(DisplayMode mode) noexcept
{
    switch (mode) {
    case DisplayMode::Face:
        return "顔モード";
    case DisplayMode::Video:
        return "映像モード";
    case DisplayMode::VideoPrivacy:
        return "プライバシーモード";
    }
    return "顔モード";
}

const char* mode_subtitle_ja(DisplayMode mode) noexcept
{
    switch (mode) {
    case DisplayMode::Face:
        return "リップシンク";
    case DisplayMode::Video:
        return "そのまま表示";
    case DisplayMode::VideoPrivacy:
        return "モザイク映像";
    }
    return "";
}

// Dim the 16-bit RGB565 sprite buffer in-place (~25% brightness) for a crisp modal backdrop.
void dim_canvas_backdrop(M5Canvas& canvas)
{
    auto* buf = static_cast<std::uint16_t*>(canvas.getBuffer());
    if (buf == nullptr) return;
    const std::size_t count = static_cast<std::size_t>(kScreenW) * static_cast<std::size_t>(kScreenH);
    for (std::size_t i = 0; i < count; ++i) {
        // M5Canvas RGB565 buffer is byte-swapped (big-endian) for SPI LCD push.
        const std::uint16_t v = static_cast<std::uint16_t>((buf[i] >> 8) | (buf[i] << 8));
        const std::uint16_t d = static_cast<std::uint16_t>((v >> 2) & 0x39E7u);
        buf[i] = static_cast<std::uint16_t>((d >> 8) | (d << 8));
    }
}

void draw_mode_icon(M5Canvas& canvas, DisplayMode mode, int cx, int cy, std::uint16_t accent)
{
    const std::uint16_t white = canvas.color565(245, 248, 255);
    const std::uint16_t dark = canvas.color565(16, 20, 30);

    switch (mode) {
    case DisplayMode::Face: {
        // Mini Stack-chan face icon
        canvas.fillRoundRect(cx - 26, cy - 20, 52, 40, 8, dark);
        canvas.drawRoundRect(cx - 26, cy - 20, 52, 40, 8, accent);
        canvas.fillCircle(cx - 11, cy - 5, 4, white);
        canvas.fillCircle(cx + 11, cy - 5, 4, white);
        canvas.fillRoundRect(cx - 10, cy + 7, 20, 5, 2, white);
        break;
    }
    case DisplayMode::Video: {
        // Camera / display screen icon
        canvas.fillRoundRect(cx - 26, cy - 18, 38, 36, 6, dark);
        canvas.drawRoundRect(cx - 26, cy - 18, 38, 36, 6, accent);
        canvas.fillCircle(cx - 7, cy, 8, accent);
        canvas.fillCircle(cx - 7, cy, 4, dark);
        canvas.fillTriangle(cx + 14, cy, cx + 26, cy - 11, cx + 26, cy + 11, accent);
        break;
    }
    case DisplayMode::VideoPrivacy: {
        // 3x3 mosaic block grid icon representing pixelation privacy
        constexpr int cell = 12;
        constexpr int gap = 2;
        constexpr int total = cell * 3 + gap * 2;
        const int x0 = cx - total / 2;
        const int y0 = cy - total / 2;
        const std::uint16_t palette[9] = {
            canvas.color565(120, 90, 180),  canvas.color565(190, 140, 255), canvas.color565(140, 110, 200),
            canvas.color565(180, 130, 240), canvas.color565(240, 210, 255), canvas.color565(170, 120, 230),
            canvas.color565(95, 75, 145),   canvas.color565(150, 115, 215), canvas.color565(115, 85, 175),
        };
        for (int r = 0; r < 3; ++r) {
            for (int c = 0; c < 3; ++c) {
                canvas.fillRoundRect(x0 + c * (cell + gap), y0 + r * (cell + gap), cell, cell, 2,
                                     palette[r * 3 + c]);
            }
        }
        canvas.drawRoundRect(x0 - 3, y0 - 3, total + 6, total + 6, 5, accent);
        break;
    }
    }
}

void draw_mode_button(M5Canvas& canvas, const Rect& rect, DisplayMode mode, bool is_pressed)
{
    const std::uint16_t accent = mode_accent_color(canvas, mode);
    const std::uint16_t bg =
        is_pressed ? canvas.color565(46, 56, 78) : canvas.color565(24, 30, 44);
    const std::uint16_t text = canvas.color565(248, 250, 255);
    const std::uint16_t sub = canvas.color565(175, 190, 212);

    canvas.fillRoundRect(rect.x, rect.y, rect.w, rect.h, 12, bg);
    canvas.drawRoundRect(rect.x, rect.y, rect.w, rect.h, 12, accent);
    if (is_pressed) {
        canvas.drawRoundRect(rect.x + 1, rect.y + 1, rect.w - 2, rect.h - 2, 11, text);
    }

    const int cx = rect.x + rect.w / 2;
    draw_mode_icon(canvas, mode, cx, rect.y + 42, accent);

    canvas.setTextDatum(lgfx::textdatum_t::middle_center);
    canvas.setFont(&fonts::lgfxJapanGothicP_16);
    canvas.setTextSize(1);
    canvas.setTextColor(text);
    canvas.drawString(mode_title_ja(mode), cx, rect.y + 88);

    canvas.setFont(&fonts::lgfxJapanGothicP_12);
    canvas.setTextColor(sub);
    canvas.drawString(mode_subtitle_ja(mode), cx, rect.y + 110);
}

void draw_mode_menu(M5Canvas& canvas, DisplayMode current_mode, int pressed_btn)
{
    dim_canvas_backdrop(canvas);

    const std::uint16_t white = canvas.color565(245, 248, 255);
    const std::uint16_t muted = canvas.color565(180, 194, 215);

    // Top margin header (tapping here closes overlay)
    canvas.setTextDatum(lgfx::textdatum_t::middle_center);
    canvas.setFont(&fonts::lgfxJapanGothicP_16);
    canvas.setTextSize(1);
    canvas.setTextColor(white);
    canvas.drawString("モード切替", kScreenW / 2, 20);

    canvas.setFont(&fonts::lgfxJapanGothicP_12);
    canvas.setTextColor(muted);
    canvas.drawString("枠外タップで閉じる", kScreenW / 2, 40);

    // Two buttons for the 2 modes other than current_mode
    const auto opts = other_modes(current_mode);
    draw_mode_button(canvas, kBtnLeft, opts[0], pressed_btn == 0);
    draw_mode_button(canvas, kBtnRight, opts[1], pressed_btn == 1);

    // Bottom margin current-mode indicator (tapping here closes overlay)
    char footer[48];
    std::snprintf(footer, sizeof(footer), "現在: %s", mode_title_ja(current_mode));
    canvas.setFont(&fonts::lgfxJapanGothicP_12);
    canvas.setTextColor(mode_accent_color(canvas, current_mode));
    canvas.drawString(footer, kScreenW / 2, 212);
}

void draw_mode_toast(M5Canvas& canvas, DisplayMode mode)
{
    constexpr int w = 228;
    constexpr int h = 42;
    constexpr int x = (kScreenW - w) / 2;
    constexpr int y = 14;

    const std::uint16_t bg = canvas.color565(18, 22, 32);
    const std::uint16_t accent = mode_accent_color(canvas, mode);

    canvas.fillRoundRect(x, y, w, h, 10, bg);
    canvas.drawRoundRect(x, y, w, h, 10, accent);

    canvas.setTextDatum(lgfx::textdatum_t::middle_center);
    canvas.setFont(&fonts::lgfxJapanGothicP_16);
    canvas.setTextSize(1);
    canvas.setTextColor(accent);
    canvas.drawString(mode_toast_ja(mode), kScreenW / 2, y + h / 2);
}

void draw_video_waiting(M5Canvas& canvas, DisplayMode mode, bool usb_connected, float yaw_deg,
                        float pitch_deg)
{
    const std::uint16_t bg = canvas.color565(14, 18, 28);
    const std::uint16_t card = canvas.color565(26, 32, 48);
    const std::uint16_t accent = mode_accent_color(canvas, mode);
    const std::uint16_t text = canvas.color565(235, 240, 248);
    const std::uint16_t muted = canvas.color565(155, 170, 192);

    canvas.fillScreen(bg);
    canvas.fillRoundRect(18, 24, kScreenW - 36, kScreenH - 48, 12, card);
    canvas.drawRoundRect(18, 24, kScreenW - 36, kScreenH - 48, 12, accent);

    canvas.setTextDatum(lgfx::textdatum_t::middle_center);
    canvas.setFont(&fonts::lgfxJapanGothicP_16);
    canvas.setTextSize(1);
    canvas.setTextColor(accent);
    canvas.drawString(mode_toast_ja(mode), kScreenW / 2, 68);

    canvas.setFont(&fonts::lgfxJapanGothicP_12);
    canvas.setTextColor(text);
    canvas.drawString(usb_connected ? "PCからの映像を待機中..." : "PCとUSB接続してください",
                      kScreenW / 2, 108);

    char angle_buf[48];
    std::snprintf(angle_buf, sizeof(angle_buf), "Yaw: %+.1f deg   Pitch: %+.1f deg",
                  static_cast<double>(yaw_deg), static_cast<double>(pitch_deg));
    canvas.setTextColor(muted);
    canvas.drawString(angle_buf, kScreenW / 2, 144);
    canvas.drawString("画面タップでモード切替", kScreenW / 2, 178);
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
    // so overlays (mode menu / toast) composite cleanly without tearing.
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
    DisplayMode last_rendered_mode =
        static_cast<DisplayMode>(st->display_mode.load(std::memory_order_relaxed));

    // Tap-to-open 2-button mode-selection overlay state machine (release-gated)
    bool menu_open = false;
    bool menu_wait_release = false;
    bool prev_pressed = false;
    int pressed_btn = -1;
    int last_touch_x = -1;
    int last_touch_y = -1;

    // Mode switch toast
    std::uint32_t toast_until_ms = 0;
    DisplayMode toast_mode = DisplayMode::Face;

    // Video/Privacy centered expression reaction popup overlay
    std::uint32_t last_expr_popup_seq = st->expr_popup_seq.load(std::memory_order_acquire);
    Expression popup_expr = Expression::Neutral;
    std::uint32_t popup_start_ms = 0;
    std::uint32_t popup_duration_ms = 0;
    std::uint32_t popup_until_ms = 0;

    // Periodic battery refresh
    std::uint32_t next_battery_ms = 0;

    // Non-blocking 2-tone confirmation chime state
    std::uint32_t chime_step2_ms = 0;
    std::uint16_t chime_step2_freq = 0;

    // M5_BASE 12-LED RGB bar & servo power (PY32 @ 0x6F) — initialized in BoardHal::begin()
    // before tasks start and verified/updated exclusively here in display_task so m5::In_I2C
    // has a single runtime owner.
    if (board != nullptr && board->has_led_bar()) {
        if (!board->ensure_py32_ready()) {
            ESP_LOGW(kTag, "PY32 pin readiness check failed");
        }
    }
    LedMode prev_led_mode = LedMode::Off;
    std::uint32_t next_led_ms = 0;
    std::uint32_t next_dance_led_ms = 0;
    std::array<std::uint8_t, BoardHal::kLedCount * 2> led_buf{};

    // Dopagaki Dance Mode state (138 BPM audio + LED strobe + disco visuals)
    bool prev_dance = false;
    std::uint32_t last_dance_eighth = 0xFFFFFFFFu;
    bool dance_touch_wait_release = false;
    std::uint8_t applied_speaker_vol = st->speaker_volume.load(std::memory_order_relaxed);
    M5.Speaker.setVolume(applied_speaker_vol);

    for (;;) {
        const std::uint32_t now = now_ms();

        // Poll M5 touch & buttons (uses m5::In_I2C safely — camera SCCB is idle)
        M5.update();

        // Update battery and verify PY32 Pin 0 (servo power) / Pin 13 (LED) every 5s
        if (board != nullptr && now >= next_battery_ms) {
            st->battery_pct.store(board->read_battery_pct(), std::memory_order_relaxed);
            if (board->has_led_bar()) {
                (void)board->ensure_py32_ready();
            }
            next_battery_ms = now + 5000;
        }

        // Check Dopagaki Dance Mode state & transitions
        bool dance_now = st->dance_active.load(std::memory_order_acquire);
        const std::uint32_t dance_start = st->dance_start_ms.load(std::memory_order_relaxed);
        const std::uint32_t dance_elapsed =
            (dance_now && now >= dance_start) ? (now - dance_start) : 0u;

        // USB disconnect failsafe: if PC communication stalls for >= 5s while dancing,
        // stop dance automatically so the robot can never get stuck dancing after a USB drop.
        if (dance_now) {
            const std::uint32_t last_rx_dance = st->last_pc_rx_ms.load(std::memory_order_relaxed);
            if (last_rx_dance != 0u && (now - last_rx_dance) >= kDanceUsbTimeoutMs) {
                ESP_LOGW(kTag, "Dance auto-stopped (PC USB link idle >= %lums)",
                         static_cast<unsigned long>(kDanceUsbTimeoutMs));
                st->dance_active.store(false, std::memory_order_release);
                st->state_notify_pending.store(true, std::memory_order_release);
                dance_now = false;
            }
        }

        // Touch handling: tapping CoreS3 screen during dance stops dance cleanly so user is never stuck
        const auto td = M5.Touch.getDetail();
        const bool pressed = td.isPressed();
        if (pressed) {
            last_touch_x = td.x;
            last_touch_y = td.y;
        }

        if (dance_now) {
            if (pressed && !prev_pressed) {
                st->dance_active.store(false, std::memory_order_release);
                st->state_notify_pending.store(true, std::memory_order_release);
                dance_now = false;
                dance_touch_wait_release = true;
                menu_open = false;
                menu_wait_release = false;
                pressed_btn = -1;
            }
        } else if (dance_touch_wait_release) {
            if (!pressed) {
                dance_touch_wait_release = false;
            }
        }

        // Apply dynamic SE / dance speaker volume (0 = Mute .. 255 = Max)
        const std::uint8_t cur_vol = st->speaker_volume.load(std::memory_order_relaxed);
        if (cur_vol != applied_speaker_vol) {
            applied_speaker_vol = cur_vol;
            M5.Speaker.setVolume(cur_vol);
            if (cur_vol == 0) {
                M5.Speaker.stop();
                chime_step2_ms = 0;
            }
        }

        // Handle dance start / stop transitions cleanly (speaker stop + LED restore)
        if (dance_now && !prev_dance) {
            menu_open = false;
            menu_wait_release = false;
            pressed_btn = -1;
            last_dance_eighth = 0xFFFFFFFFu;
            next_dance_led_ms = 0;
            if (board != nullptr && board->has_led_bar()) {
                (void)board->ensure_py32_ready();
            }
            M5.Speaker.setVolume(cur_vol);
        } else if (!dance_now && prev_dance) {
            M5.Speaker.stop();
            M5.Speaker.setVolume(cur_vol);
            last_dance_eighth = 0xFFFFFFFFu;
            // Restore pre-dance LED state immediately (clear if normal LED mode is OFF)
            if (board != nullptr && board->has_led_bar()) {
                const auto cur_led_mode =
                    static_cast<LedMode>(st->led_mode.load(std::memory_order_relaxed));
                if (cur_led_mode == LedMode::Off) {
                    (void)board->led_clear();
                }
                prev_led_mode = LedMode::Off;
                next_led_ms = 0;
            }
        }
        prev_dance = dance_now;

        // Non-blocking 138 BPM 8-bit Chinese-pentatonic Eurobeat melody sequencer
        if (dance_now && cur_vol > 0 && st->dance_sound_enabled.load(std::memory_order_relaxed)) {
            const std::uint32_t eighth_idx = dance_elapsed / kDanceEighthMs;
            if (eighth_idx != last_dance_eighth) {
                last_dance_eighth = eighth_idx;
                const auto& note = kDanceMelody[eighth_idx % kDanceMelody.size()];
                if (note.freq_hz > 0 && note.dur_ms > 0) {
                    M5.Speaker.tone(static_cast<float>(note.freq_hz), note.dur_ms);
                }
            }
        }

        // Update M5_BASE RGB LED bar on the same m5::In_I2C owner task
        if (board != nullptr && board->has_led_bar()) {
            if (dance_now) {
                if (now >= next_dance_led_ms) {
                    // High-tension beat-synced fast rainbow chase (~3x faster) + gold/white downbeat strobe
                    const float beat_phase =
                        static_cast<float>(dance_elapsed % kDanceBeatMs) /
                        static_cast<float>(kDanceBeatMs);
                    const bool downbeat_flash = (beat_phase < 0.16f);
                    const float base_hue =
                        static_cast<float>(dance_elapsed % 900u) * (360.0f / 900.0f);
                    for (std::size_t i = 0; i < BoardHal::kLedCount; ++i) {
                        std::uint8_t r = 0, g = 0, b = 0;
                        if (downbeat_flash && ((i & 1u) == 0u)) {
                            r = 180;
                            g = 160;
                            b = 100;
                        } else {
                            const float hue =
                                base_hue + static_cast<float>(i) * (360.0f / BoardHal::kLedCount);
                            hsv_to_rgb(hue, 120, r, g, b);
                        }
                        BoardHal::pack_rgb565_le(&led_buf[i * 2], r, g, b);
                    }
                    (void)board->led_write_rgb565_le(led_buf.data(), BoardHal::kLedCount);
                    next_dance_led_ms = now + kDanceLedPeriodMs;
                }
            } else {
                const auto cur_led_mode =
                    static_cast<LedMode>(st->led_mode.load(std::memory_order_relaxed));
                if (cur_led_mode == LedMode::Rainbow) {
                    if (prev_led_mode != LedMode::Rainbow || now >= next_led_ms) {
                        if (prev_led_mode != LedMode::Rainbow) {
                            (void)board->ensure_py32_ready();
                        }
                        const std::uint8_t brightness =
                            st->led_brightness.load(std::memory_order_relaxed);
                        // Rotate full 360 deg rainbow every ~3.0 seconds
                        const float base_hue =
                            static_cast<float>(now % 3000u) * (360.0f / 3000.0f);
                        for (std::size_t i = 0; i < BoardHal::kLedCount; ++i) {
                            const float hue =
                                base_hue + static_cast<float>(i) * (360.0f / BoardHal::kLedCount);
                            std::uint8_t r = 0, g = 0, b = 0;
                            hsv_to_rgb(hue, brightness, r, g, b);
                            BoardHal::pack_rgb565_le(&led_buf[i * 2], r, g, b);
                        }
                        (void)board->led_write_rgb565_le(led_buf.data(), BoardHal::kLedCount);
                        next_led_ms = now + kLedRainbowPeriodMs;
                    }
                } else if (prev_led_mode != LedMode::Off) {
                    (void)board->led_clear();
                }
                prev_led_mode = cur_led_mode;
            }
        }

        // Play volume-change sample chime when requested (skip while muted or dancing)
        if (st->volume_sample_pending.exchange(false, std::memory_order_acq_rel)) {
            if (!dance_now && cur_vol > 0) {
                M5.Speaker.setVolume(cur_vol);
                M5.Speaker.tone(660.0f, 70);
                chime_step2_freq = 880;
                chime_step2_ms = now + 85;
            }
        }

        // Play pending second chime tone if scheduled (skip while dancing or muted)
        if (!dance_now && chime_step2_ms != 0 && now >= chime_step2_ms) {
            if (cur_vol > 0) {
                M5.Speaker.tone(static_cast<float>(chime_step2_freq), 90);
            }
            chime_step2_ms = 0;
        }

        // Handle PC-requested beep (skip while dancing or muted)
        if (st->beep_pending.exchange(false, std::memory_order_acq_rel)) {
            if (!dance_now && cur_vol > 0) {
                const std::uint16_t f = st->beep_freq_hz.load(std::memory_order_relaxed);
                const std::uint16_t d = st->beep_duration_ms.load(std::memory_order_relaxed);
                if (f >= 100 && f <= 8000 && d >= 10 && d <= 2000) {
                    M5.Speaker.tone(static_cast<float>(f), d);
                }
            }
        }

        // Touch state machine for tap-to-open 2-button mode menu (inactive while dancing)
        if (!dance_now && !dance_touch_wait_release) {
            if (!menu_open) {
                if (pressed && !prev_pressed) {
                    // Open menu on rising edge; wait for finger release before accepting a selection
                    menu_open = true;
                    menu_wait_release = true;
                    pressed_btn = -1;
                }
            } else if (menu_wait_release) {
                if (!pressed) {
                    menu_wait_release = false;
                }
            } else {
                if (pressed) {
                    pressed_btn = hit_test_menu_button(last_touch_x, last_touch_y);
                } else if (prev_pressed) {
                    // Finger lifted: commit selection if released inside a button, else dismiss cleanly
                    const int hit = hit_test_menu_button(last_touch_x, last_touch_y);
                    if (hit == 0 || hit == 1) {
                        const auto cur =
                            static_cast<DisplayMode>(st->display_mode.load(std::memory_order_relaxed));
                        const auto opts = other_modes(cur);
                        st->request_mode(opts[hit], /*source=*/0);
                    }
                    menu_open = false;
                    pressed_btn = -1;
                }
            }
        }
        prev_pressed = pressed;

        // Trigger confirmation toast & chime on any mode change (touch menu or PC)
        if (st->mode_toast_pending.exchange(false, std::memory_order_acq_rel)) {
            toast_mode = static_cast<DisplayMode>(st->display_mode.load(std::memory_order_relaxed));
            toast_until_ms = now + kToastDurationMs;
            // Close menu if PC triggered a mode switch while overlay was open
            if (st->mode_changed_source.load(std::memory_order_relaxed) != 0) {
                menu_open = false;
                menu_wait_release = false;
                pressed_btn = -1;
            }
            if (cur_vol > 0) {
                if (toast_mode == DisplayMode::Video) {
                    M5.Speaker.tone(660.0f, 80);
                    chime_step2_freq = 880;
                    chime_step2_ms = now + 95;
                } else if (toast_mode == DisplayMode::VideoPrivacy) {
                    M5.Speaker.tone(740.0f, 80);
                    chime_step2_freq = 988;
                    chime_step2_ms = now + 95;
                } else {
                    M5.Speaker.tone(880.0f, 80);
                    chime_step2_freq = 660;
                    chime_step2_ms = now + 95;
                }
            }
        }

        const auto mode = static_cast<DisplayMode>(st->display_mode.load(std::memory_order_relaxed));

        // Clear cached video buffer whenever switching modes so an unblurred frame
        // from VIDEO mode never lingers on screen after entering VIDEO_PRIVACY.
        if (mode != last_rendered_mode) {
            last_rendered_mode = mode;
            has_decoded_video = false;
            popup_until_ms = 0;
            if (has_video_canvas) {
                video_canvas.fillScreen(TFT_BLACK);
            }
        }

        // Consume expression popup triggers (only display in VIDEO / VIDEO_PRIVACY modes;
        // Neutral clears any active popup and shows nothing).
        const std::uint32_t cur_popup_seq = st->expr_popup_seq.load(std::memory_order_acquire);
        if (cur_popup_seq != last_expr_popup_seq) {
            last_expr_popup_seq = cur_popup_seq;
            const auto req_expr =
                static_cast<Expression>(st->expr_popup_expr.load(std::memory_order_relaxed));
            const std::uint16_t req_dur =
                st->expr_popup_duration_ms.load(std::memory_order_relaxed);
            if (!dance_now && is_video_mode(mode) && req_expr != Expression::Neutral &&
                req_expr != Expression::Sleepy) {
                popup_expr = req_expr;
                popup_start_ms = now;
                popup_duration_ms = (req_dur >= 500 && req_dur <= 10000) ? req_dur : 2600u;
                popup_until_ms = now + popup_duration_ms;
            } else {
                popup_until_ms = 0;
            }
        }
        if (dance_now || !is_video_mode(mode)) {
            popup_until_ms = 0;
        }

        const std::uint32_t last_rx = st->last_pc_rx_ms.load(std::memory_order_relaxed);
        const bool usb_connected = (last_rx != 0) && ((now - last_rx) < 10000u);

        const float yaw_deg =
            static_cast<float>(st->current_yaw_x10.load(std::memory_order_relaxed)) * 0.1f;
        const float pitch_deg =
            static_cast<float>(st->current_pitch_x10.load(std::memory_order_relaxed)) * 0.1f;

        if (dance_now) {
            avatar.render_dance(canvas, now, dance_elapsed, usb_connected);
        } else if (mode == DisplayMode::Face) {
            const std::uint32_t last_lip = st->last_lip_sync_ms.load(std::memory_order_relaxed);
            float mouth_open = 0.0f;
            if (last_lip != 0 && (now - last_lip) < kLipSyncTimeoutMs) {
                mouth_open =
                    static_cast<float>(st->mouth_open_u8.load(std::memory_order_relaxed)) / 255.0f;
            }
            const auto expr =
                static_cast<Expression>(st->expression.load(std::memory_order_relaxed));
            const float gaze_x = std::clamp(yaw_deg / 75.0f, -1.0f, 1.0f);
            const float gaze_y = std::clamp(-pitch_deg / 90.0f, -1.0f, 1.0f);

            avatar.render(canvas, now, mouth_open, expr, gaze_x, gaze_y, usb_connected);
        } else {
            std::uint32_t video_ts = 0;
            std::uint8_t video_flags = 0;
            if (st->copy_video_frame(jpg_buf, last_video_seq, video_ts, video_flags)) {
                const bool is_privacy_frame = (video_flags & SharedState::kVideoFlagPrivacy) != 0;
                const bool want_privacy = (mode == DisplayMode::VideoPrivacy);
                // Guard against displaying stale in-flight unblurred frames in VIDEO_PRIVACY
                // (or stale mosaic frames in normal VIDEO mode) across mode transitions.
                if (is_privacy_frame == want_privacy && has_video_canvas) {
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
                draw_video_waiting(canvas, mode, usb_connected, yaw_deg, pitch_deg);
            }

            // Centered expression icon popup layered cleanly over video / privacy mosaic
            if (now < popup_until_ms && popup_duration_ms > 0) {
                AvatarRenderer::render_expression_popup(canvas, popup_expr, now - popup_start_ms,
                                                        popup_duration_ms);
            }
        }

        // Overlays (composited on PSRAM sprite -> completely flicker-free)
        if (menu_open) {
            draw_mode_menu(canvas, mode, pressed_btn);
        } else if (now < toast_until_ms) {
            draw_mode_toast(canvas, toast_mode);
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
