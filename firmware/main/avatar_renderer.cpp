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

    // Subtle idle breathing offset (-1..+1 phase & pixel offset)
    const float breath_phase = std::sin(static_cast<float>(now_ms) * 0.0022f);
    const float breath = breath_phase * 2.5f;

    const std::uint16_t bg = canvas.color565(0, 0, 0);
    const std::uint16_t fg = canvas.color565(255, 255, 255);
    const std::uint16_t blush = canvas.color565(255, 110, 140);
    const std::uint16_t heart_col = canvas.color565(255, 100, 140);
    const std::uint16_t surprise_col = canvas.color565(255, 220, 60);
    const std::uint16_t anger_col = canvas.color565(255, 95, 95);
    const std::uint16_t sad_col = canvas.color565(115, 190, 255);
    const std::uint16_t doubt_col = canvas.color565(130, 215, 255);

    canvas.fillScreen(bg);

    // Per-expression Stack-chan ambient effects (top-right, clear of eyes/brows & status dot)
    if (expr == Expression::Happy) {
        // Cute pulsing vector heart mark in upper-right
        const int hx = 278;
        const int hy = 46;
        const float r = 12.0f + 1.8f * breath_phase;
        const int lobe_r = static_cast<int>(std::lround(r * 0.56f));
        const int lobe_dx = static_cast<int>(std::lround(r * 0.52f));
        const int lobe_dy = static_cast<int>(std::lround(r * 0.25f));
        const int tang_dx = lobe_dx + static_cast<int>(std::lround(lobe_r * 0.72f));
        const int tang_y = hy - lobe_dy + static_cast<int>(std::lround(lobe_r * 0.72f));
        const int tip_y = hy + static_cast<int>(std::lround(r * 1.15f));
        canvas.fillCircle(hx - lobe_dx, hy - lobe_dy, lobe_r, heart_col);
        canvas.fillCircle(hx + lobe_dx, hy - lobe_dy, lobe_r, heart_col);
        canvas.fillTriangle(hx - lobe_dx, hy - lobe_dy, hx + lobe_dx, hy - lobe_dy, hx, tip_y,
                            heart_col);
        canvas.fillTriangle(hx - tang_dx, tang_y, hx + tang_dx, tang_y, hx, tip_y, heart_col);
    } else if (expr == Expression::Surprised) {
        // Bold double exclamation mark (`!!`) in upper-right
        const int bob = static_cast<int>(std::lround(breath_phase * 2.0f));
        const int top_y = 28 + bob;
        const int bot_y = 52 + bob;
        const int dot_y = bot_y + 9;
        for (int bx : {269, 287}) {
            canvas.fillCircle(bx, top_y + 4, 4, surprise_col);
            canvas.fillTriangle(bx - 4, top_y + 4, bx + 4, top_y + 4, bx - 2, bot_y, surprise_col);
            canvas.fillTriangle(bx + 4, top_y + 4, bx + 2, bot_y, bx - 2, bot_y, surprise_col);
            canvas.fillCircle(bx, bot_y, 2, surprise_col);
            canvas.fillCircle(bx, dot_y, 4, surprise_col);
        }
    } else if (expr == Expression::Angry) {
        // Classic pulsing `#` anger mark (stackchan-idf style)
        const int cx = 278;
        const int cy = 48;
        const int rr = static_cast<int>(std::lround(11.0f + 2.5f * breath_phase));
        const int bar = std::max(6, (rr * 2) / 3);
        const int half_bar = bar / 2;
        canvas.fillRect(cx - half_bar, cy - rr, bar, rr * 2, anger_col);
        canvas.fillRect(cx - rr, cy - half_bar, rr * 2, bar, anger_col);
        if (bar > 4) {
            canvas.fillRect(cx - half_bar + 2, cy - rr, bar - 4, rr * 2, bg);
            canvas.fillRect(cx - rr, cy - half_bar + 2, rr * 2, bar - 4, bg);
        }
    } else if (expr == Expression::Sad) {
        // Classic Stack-chan gloom/chill vertical lines (stackchan-idf style)
        const int cx = 274;
        const int top_y = 14;
        const int h = static_cast<int>(std::lround(28.0f + std::fabs(4.0f * breath_phase)));
        canvas.fillRect(cx - 10, top_y, 3, h / 2, sad_col);
        canvas.fillRect(cx, top_y, 3, (h * 3) / 4, sad_col);
        canvas.fillRect(cx + 10, top_y, 3, h, sad_col);
    } else if (expr == Expression::Doubt) {
        // Clean vector question mark (`?`) in upper-right (no sweat drop)
        const int bob = static_cast<int>(std::lround(breath_phase * 2.0f));
        const int qx = 278;
        const int top_cy = 39 + bob;
        // Upper hook arc (outer r=11, inner r=6 -> 5px stroke, clockwise from 185 deg to 50 deg)
        canvas.fillArc(qx, top_cy, 11, 6, 185.0f, 50.0f, doubt_col);
        canvas.fillCircle(qx - 8, top_cy - 1, 2, doubt_col);
        canvas.fillCircle(qx + 5, top_cy + 6, 2, doubt_col);
        // Diagonal neck into vertical stem
        canvas.fillTriangle(qx + 7, top_cy + 8, qx + 3, top_cy + 4, qx + 2, top_cy + 13,
                            doubt_col);
        canvas.fillTriangle(qx + 3, top_cy + 4, qx + 2, top_cy + 13, qx - 2, top_cy + 9,
                            doubt_col);
        canvas.fillCircle(qx, top_cy + 11, 2, doubt_col);
        canvas.fillRoundRect(qx - 2, top_cy + 11, 5, 7, 2, doubt_col);
        // Dot
        canvas.fillCircle(qx, top_cy + 25, 3, doubt_col);
    }

    const int gx = static_cast<int>(std::lround(smooth_gaze_x_ * 12.0f));
    const int gy = static_cast<int>(std::lround(smooth_gaze_y_ * 8.0f + breath));

    // Left and right eye centers (classic Stack-chan proportions on 320x240)
    const int lx = 90 + gx;
    const int rx = 230 + gx;
    const int ey = 94 + gy;
    const int eye_r = (expr == Expression::Surprised) ? 12 : 9;

    auto draw_eye = [&](int cx, int cy, bool is_screen_left) {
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
            } else if (expr == Expression::Angry || expr == Expression::Sad) {
                // Classic Stack-chan angled upper-corner eyelid mask:
                // Angry slopes down toward center (\ /), Sad slopes down toward outside (/ \)
                const bool mask_left_corner =
                    (expr == Expression::Angry) ? !is_screen_left : is_screen_left;
                const int x2 = mask_left_corner ? (cx - eye_r - 1) : (cx + eye_r + 1);
                canvas.fillTriangle(cx - eye_r - 1, cy - eye_r - 1, cx + eye_r + 1,
                                    cy - eye_r - 1, x2, cy + 1, bg);
            } else if (expr == Expression::Doubt) {
                // Skeptical flat top eyelid (slightly deeper on screen-left for asymmetric look)
                const int lid_h = is_screen_left ? (eye_r - 1) : (eye_r - 3);
                canvas.fillRect(cx - eye_r - 1, cy - eye_r - 1, (eye_r + 1) * 2, lid_h, bg);
            }
        }
    };

    draw_eye(lx, ey, /*is_screen_left=*/true);
    draw_eye(rx, ey, /*is_screen_left=*/false);

    // Expressive eyebrows for Angry and Sad (classic Stack-chan tilted parallelograms)
    auto draw_tilted_brow = [&](int cx, int cy, int w, int h, int dy_right_minus_left) {
        const int hw = w / 2;
        const int hh = h / 2;
        const int dy = dy_right_minus_left / 2;
        const int x1 = cx - hw;
        const int x2 = cx + hw;
        const int y1 = cy - dy;
        const int y2 = cy + dy;
        canvas.fillTriangle(x1, y1 - hh, x1, y1 + hh, x2, y2 - hh, fg);
        canvas.fillTriangle(x1, y1 + hh, x2, y2 - hh, x2, y2 + hh, fg);
    };

    if (expr == Expression::Angry) {
        // V-shaped furrowed angry brows (\ /)
        draw_tilted_brow(lx, ey - 22, 34, 5, +10);
        draw_tilted_brow(rx, ey - 22, 34, 5, -10);
    } else if (expr == Expression::Sad) {
        // Drooping sad brows (/ \)
        draw_tilted_brow(lx, ey - 24, 32, 4, -9);
        draw_tilted_brow(rx, ey - 24, 32, 4, +9);
    }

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

    if (expr == Expression::Surprised) {
        // Larger vertically elongated oval mouth, smoothly expanding with lip-sync
        const int surp_rx = 16 + static_cast<int>(std::lround(8.0f * smooth_mouth_));
        const int surp_ry = 26 + static_cast<int>(std::lround(10.0f * smooth_mouth_));
        canvas.fillEllipse(mx, my + 8, surp_rx, surp_ry, fg);
    } else if (expr == Expression::Sad && smooth_mouth_ < 0.22f) {
        // Gentle downward-curving sad mouth when quiet (opens into lip-sync pill when speaking)
        canvas.fillEllipse(mx, my + 8, 24, 12, fg);
        canvas.fillEllipse(mx, my + 12, 22, 11, bg);
        canvas.fillRect(mx - 26, my + 8, 52, 16, bg);
    } else if (expr == Expression::Angry && smooth_mouth_ < 0.22f) {
        // Tense downturned mouth when quiet (opens into lip-sync pill when speaking)
        canvas.fillEllipse(mx, my + 6, 22, 9, fg);
        canvas.fillEllipse(mx, my + 11, 20, 8, bg);
        canvas.fillRect(mx - 24, my + 7, 48, 14, bg);
    } else if (expr == Expression::Doubt && smooth_mouth_ < 0.22f) {
        // Subtle asymmetric flat skeptical mouth when quiet
        const int dmx = mx + 6;
        canvas.fillTriangle(dmx - 22, my + 2, dmx - 22, my - 3, dmx + 22, my - 5, fg);
        canvas.fillTriangle(dmx - 22, my + 2, dmx + 22, my - 5, dmx + 22, my, fg);
    } else {
        const int radius = std::min(mw, mh) / 2;
        canvas.fillRoundRect(mx - mw / 2, my - mh / 2, mw, mh, radius, fg);
    }

    // Subtle connection indicator dot in top-right corner
    const std::uint16_t dot_col =
        usb_connected ? canvas.color565(60, 210, 110) : canvas.color565(220, 160, 40);
    canvas.fillCircle(308, 12, 4, dot_col);
}

} // namespace telepresence
