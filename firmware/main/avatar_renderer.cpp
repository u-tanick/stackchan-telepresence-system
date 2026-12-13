#include "avatar_renderer.hpp"

#include <algorithm>
#include <cmath>

namespace telepresence {

std::uint32_t AvatarRenderer::next_rand()
{
    std::uint32_t x = rng_state_;
    x ^= x << 13;
    x ^= x >> 17;
    x ^= x << 5;
    rng_state_ = x;
    return x;
}

void AvatarRenderer::render(M5Canvas& canvas, std::uint32_t now_ms, float target_mouth_open,
                            Expression expr, float gaze_x, float gaze_y, bool usb_connected)
{
    // Smooth interpolation for responsive yet natural lip-sync & gaze
    target_mouth_open = std::clamp(target_mouth_open, 0.0f, 1.0f);
    const float mouth_alpha = (target_mouth_open > smooth_mouth_) ? 0.55f : 0.30f;
    smooth_mouth_ += (target_mouth_open - smooth_mouth_) * mouth_alpha;

    gaze_x = std::clamp(gaze_x, -1.0f, 1.0f);
    gaze_y = std::clamp(gaze_y, -1.0f, 1.0f);
    smooth_gaze_x_ += (gaze_x - smooth_gaze_x_) * 0.2f;
    smooth_gaze_y_ += (gaze_y - smooth_gaze_y_) * 0.2f;

    // Blink state machine (natural 150ms blink every 2.8s .. 5.8s)
    float eye_open = 1.0f;
    if (!blinking_ && now_ms >= next_blink_ms_) {
        blinking_ = true;
        blink_start_ms_ = now_ms;
    }
    if (blinking_) {
        const std::uint32_t dt = now_ms - blink_start_ms_;
        constexpr std::uint32_t kBlinkDurationMs = 150;
        if (dt >= kBlinkDurationMs) {
            blinking_ = false;
            next_blink_ms_ = now_ms + 2800 + (next_rand() % 3000);
            eye_open = 1.0f;
        } else {
            const float phase = static_cast<float>(dt) / static_cast<float>(kBlinkDurationMs);
            eye_open = std::fabs(1.0f - 2.0f * phase);
        }
    }

    // Subtle idle breathing offset
    const float breath = std::sin(static_cast<float>(now_ms) * 0.0022f) * 2.5f;

    const std::uint16_t bg = canvas.color565(0, 0, 0);
    const std::uint16_t fg = canvas.color565(255, 255, 255);
    const std::uint16_t blush = canvas.color565(255, 110, 140);

    canvas.fillScreen(bg);

    const int gx = static_cast<int>(std::lround(smooth_gaze_x_ * 12.0f));
    const int gy = static_cast<int>(std::lround(smooth_gaze_y_ * 8.0f + breath));

    // Left and right eye centers (classic Stack-chan proportions on 320x240)
    const int lx = 90 + gx;
    const int rx = 230 + gx;
    const int ey = 94 + gy;
    const int eye_r = (expr == Expression::Surprised) ? 12 : 9;

    auto draw_eye = [&](int cx, int cy) {
        if (expr == Expression::Happy) {
            // Happy smiling arc eye
            canvas.fillCircle(cx, cy, eye_r + 2, fg);
            canvas.fillCircle(cx, cy + 5, eye_r + 1, bg);
            canvas.fillRect(cx - eye_r - 3, cy + 4, (eye_r + 3) * 2, eye_r + 4, bg);
            return;
        }

        const int half_h = std::max(1, static_cast<int>(std::lround(eye_r * eye_open)));
        if (half_h <= 2) {
            canvas.fillRoundRect(cx - eye_r, cy - 2, eye_r * 2, 4, 2, fg);
        } else {
            canvas.fillEllipse(cx, cy, eye_r, half_h, fg);
            if (expr == Expression::Sleepy) {
                // Half-closed sleepy upper lid
                canvas.fillRect(cx - eye_r - 1, cy - eye_r - 1, (eye_r + 1) * 2, eye_r + 1, bg);
            }
        }
    };

    draw_eye(lx, ey);
    draw_eye(rx, ey);

    // Optional soft cheeks for Happy expression
    if (expr == Expression::Happy) {
        canvas.fillEllipse(lx - 18, ey + 24, 12, 6, blush);
        canvas.fillEllipse(rx + 18, ey + 24, 12, 6, blush);
    }

    // Mouth with smooth lip-sync openness
    const int mx = 160 + static_cast<int>(std::lround(smooth_gaze_x_ * 6.0f));
    const int my = 152 + static_cast<int>(std::lround(breath));

    const int min_w = 50;
    const int max_w = 88;
    const int min_h = 5;
    const int max_h = 46;

    int mw = min_w + static_cast<int>(std::lround((max_w - min_w) * (1.0f - smooth_mouth_ * 0.35f)));
    int mh = min_h + static_cast<int>(std::lround((max_h - min_h) * smooth_mouth_));

    if (expr == Expression::Surprised && smooth_mouth_ < 0.3f) {
        mw = 28;
        mh = 28;
    }

    const int radius = std::min(mw, mh) / 2;
    canvas.fillRoundRect(mx - mw / 2, my - mh / 2, mw, mh, radius, fg);

    // Subtle connection indicator dot in top-right corner
    const std::uint16_t dot_col =
        usb_connected ? canvas.color565(60, 210, 110) : canvas.color565(220, 160, 40);
    canvas.fillCircle(308, 12, 4, dot_col);
}

} // namespace telepresence
