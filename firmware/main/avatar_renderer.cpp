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

namespace {

std::uint16_t hsv565(M5Canvas& canvas, float hue_deg, float sat, float val)
{
    while (hue_deg < 0.0f) hue_deg += 360.0f;
    while (hue_deg >= 360.0f) hue_deg -= 360.0f;
    const float c = val * sat;
    const float sector = hue_deg / 60.0f;
    const int idx = static_cast<int>(sector) % 6;
    const float frac = sector - static_cast<float>(idx);
    const float x = c * (1.0f - std::fabs(2.0f * frac - 1.0f));
    const float m = val - c;
    float r = 0.0f, g = 0.0f, b = 0.0f;
    switch (idx) {
    case 0: r = c; g = x; b = 0.0f; break;
    case 1: r = x; g = c; b = 0.0f; break;
    case 2: r = 0.0f; g = c; b = x; break;
    case 3: r = 0.0f; g = x; b = c; break;
    case 4: r = x; g = 0.0f; b = c; break;
    default: r = c; g = 0.0f; b = x; break;
    }
    return canvas.color565(
        static_cast<std::uint8_t>(std::clamp((r + m) * 255.0f, 0.0f, 255.0f)),
        static_cast<std::uint8_t>(std::clamp((g + m) * 255.0f, 0.0f, 255.0f)),
        static_cast<std::uint8_t>(std::clamp((b + m) * 255.0f, 0.0f, 255.0f)));
}

void draw_sparkle(M5Canvas& canvas, int cx, int cy, int r, std::uint16_t col)
{
    const int inner = std::max(2, r / 3);
    canvas.fillTriangle(cx, cy - r, cx - inner, cy, cx + inner, cy, col);
    canvas.fillTriangle(cx, cy + r, cx - inner, cy, cx + inner, cy, col);
    canvas.fillTriangle(cx - r, cy, cx, cy - inner, cx, cy + inner, col);
    canvas.fillTriangle(cx + r, cy, cx, cy - inner, cx, cy + inner, col);
}

void draw_music_note(M5Canvas& canvas, int x, int y, std::uint16_t col)
{
    canvas.fillEllipse(x, y, 5, 4, col);
    canvas.fillRect(x + 3, y - 16, 3, 16, col);
    canvas.fillTriangle(x + 5, y - 16, x + 5, y - 10, x + 13, y - 12, col);
}

void draw_mini_heart(M5Canvas& canvas, int hx, int hy, int r, std::uint16_t col)
{
    const int lr = std::max(3, (r * 56) / 100);
    const int dx = std::max(3, (r * 52) / 100);
    canvas.fillCircle(hx - dx, hy - 2, lr, col);
    canvas.fillCircle(hx + dx, hy - 2, lr, col);
    canvas.fillTriangle(hx - dx - lr + 1, hy + 1, hx + dx + lr - 1, hy + 1, hx, hy + r, col);
}

} // namespace

void AvatarRenderer::render_dance(M5Canvas& canvas, std::uint32_t /*now_ms*/,
                                  std::uint32_t dance_elapsed_ms, bool usb_connected)
{
    constexpr std::uint32_t kBeatMs = 435; // 138 BPM
    const std::uint32_t beat_idx = dance_elapsed_ms / kBeatMs;
    const float beat_phase =
        static_cast<float>(dance_elapsed_ms % kBeatMs) / static_cast<float>(kBeatMs);
    const float beat_pulse = std::exp(-beat_phase * 4.5f); // 1.0 on downbeat, decays rapidly
    const float base_hue = std::fmod(static_cast<float>(dance_elapsed_ms) * 0.24f, 360.0f);

    // 1. Cyberpunk neon disco backdrop pulsing with each beat
    const std::uint16_t bg_col = hsv565(canvas, base_hue + 210.0f, 0.80f, 0.08f + 0.14f * beat_pulse);
    canvas.fillScreen(bg_col);

    // Pulsing neon disco ring behind the face
    const int ring_r = 74 + static_cast<int>(std::lround(26.0f * beat_pulse));
    const std::uint16_t ring_col = hsv565(canvas, base_hue + 40.0f, 0.95f, 0.35f + 0.45f * beat_pulse);
    canvas.drawCircle(160, 118, ring_r, ring_col);
    canvas.drawCircle(160, 118, ring_r + 1, ring_col);

    // 2. Sweeping disco laser beams from top-left and top-right corners
    const float t_rad = static_cast<float>(dance_elapsed_ms) * 0.0055f;
    for (int i = 0; i < 3; ++i) {
        const float a = std::sin(t_rad + static_cast<float>(i) * 1.1f);
        const int tx_l = 160 + static_cast<int>(std::lround(a * 155.0f));
        const int tx_r = 160 - static_cast<int>(std::lround(a * 155.0f));
        const std::uint16_t c1 = hsv565(canvas, base_hue + static_cast<float>(i) * 95.0f, 1.0f, 0.55f);
        const std::uint16_t c2 = hsv565(canvas, base_hue + 180.0f + static_cast<float>(i) * 95.0f, 1.0f, 0.55f);
        canvas.drawLine(0, 0, tx_l, 239, c1);
        canvas.drawLine(1, 0, tx_l + 2, 239, c1);
        canvas.drawLine(319, 0, tx_r, 239, c2);
        canvas.drawLine(318, 0, tx_r - 2, 239, c2);
    }

    // 3. Animated neon rainbow bottom equalizer bars (16 bars pulsing on the beat)
    constexpr int kBars = 16;
    constexpr int kBarW = 16;
    constexpr int kBarStep = 20;
    for (int i = 0; i < kBars; ++i) {
        const float wave = 0.5f + 0.5f * std::sin(t_rad * 2.2f + static_cast<float>(i) * 0.65f);
        const int h = 12 + static_cast<int>(std::lround((14.0f + 34.0f * beat_pulse) * (0.35f + 0.65f * wave)));
        const std::uint16_t bcol = hsv565(canvas, base_hue + static_cast<float>(i) * 22.0f, 1.0f, 0.85f);
        const int bx = 2 + i * kBarStep;
        canvas.fillRoundRect(bx, 240 - h, kBarW, h, 3, bcol);
    }

    // 4. Floating sparkles, musical notes, hearts & `!!` around the face
    const int bob1 = static_cast<int>(std::lround(std::sin(t_rad * 1.6f) * 9.0f));
    const int bob2 = static_cast<int>(std::lround(std::cos(t_rad * 1.9f) * 9.0f));
    const std::uint16_t gold = canvas.color565(255, 235, 65);
    const std::uint16_t cyan = canvas.color565(65, 245, 255);
    const std::uint16_t pink = canvas.color565(255, 100, 175);
    const std::uint16_t lime = canvas.color565(130, 255, 90);

    draw_sparkle(canvas, 34, 42 + bob1, 10 + static_cast<int>(4.0f * beat_pulse), gold);
    draw_sparkle(canvas, 286, 44 - bob1, 10 + static_cast<int>(4.0f * beat_pulse), cyan);
    draw_music_note(canvas, 26, 134 + bob2, lime);
    draw_music_note(canvas, 284, 130 - bob2, gold);
    draw_mini_heart(canvas, 42, 176 - bob1, 9 + static_cast<int>(3.0f * beat_pulse), pink);

    // Tiny hype `!!` on right side pulsing on beat
    const int ex_y = 158 + bob2;
    for (int ex_x : {278, 290}) {
        canvas.fillRoundRect(ex_x - 2, ex_y, 5, 15, 2, gold);
        canvas.fillCircle(ex_x, ex_y + 20, 3, gold);
    }

    // Neon beat-strobe screen border
    const std::uint16_t border_col = hsv565(canvas, base_hue, 1.0f, 0.65f + 0.35f * beat_pulse);
    canvas.drawRect(0, 0, 320, 240, border_col);
    canvas.drawRect(1, 1, 318, 238, border_col);
    if (beat_pulse > 0.55f) {
        canvas.drawRect(2, 2, 316, 236, canvas.color565(255, 255, 255));
    }

    // 5. Super-hyped bouncing Stack-chan face synced to 138 BPM!
    constexpr float kPi = 3.14159265f;
    const int bounce_y = -static_cast<int>(std::lround(14.0f * std::sin(beat_phase * kPi)));
    const float sway_phase = (static_cast<float>(beat_idx % 4u) + beat_phase) * (kPi * 0.5f);
    const int sway_x = static_cast<int>(std::lround(12.0f * std::sin(sway_phase)));

    const int lx = 94 + sway_x;
    const int rx = 226 + sway_x;
    const int ey = 92 + bounce_y;
    const int mx = 160 + sway_x;
    const int my = 148 + bounce_y;

    const std::uint16_t white = canvas.color565(255, 255, 255);
    const std::uint16_t dark = canvas.color565(12, 8, 28);
    const std::uint32_t style_idx = (beat_idx / 2u) % 4u;

    // Soft dark halo behind face features so white eyes/mouth always pop over lasers
    canvas.fillEllipse(mx, ey + 28, 102, 68, dark);

    // Eyes: cycle 4 hype styles every 2 beats
    auto draw_happy_arc_eye = [&](int cx, int cy) {
        canvas.fillCircle(cx, cy, 13, white);
        canvas.fillCircle(cx, cy + 6, 12, dark);
        canvas.fillRect(cx - 15, cy + 5, 30, 15, dark);
    };
    if (style_idx == 0) {
        draw_happy_arc_eye(lx, ey);
        draw_happy_arc_eye(rx, ey);
        canvas.fillEllipse(lx - 18, ey + 24, 14, 7, pink);
        canvas.fillEllipse(rx + 18, ey + 24, 14, 7, pink);
    } else if (style_idx == 1) {
        // Sparkling star eyes
        const int sr = 13 + static_cast<int>(std::lround(4.0f * beat_pulse));
        draw_sparkle(canvas, lx, ey, sr, gold);
        draw_sparkle(canvas, rx, ey, sr, cyan);
        canvas.fillCircle(lx, ey, 4, white);
        canvas.fillCircle(rx, ey, 4, white);
    } else if (style_idx == 2) {
        // Hyped big wide eyes
        const int er = 12 + static_cast<int>(std::lround(2.0f * beat_pulse));
        canvas.fillCircle(lx, ey, er, white);
        canvas.fillCircle(rx, ey, er, white);
        canvas.fillCircle(lx + 3, ey - 3, 4, cyan);
        canvas.fillCircle(rx + 3, ey - 3, 4, pink);
    } else {
        // Winking excited face
        draw_happy_arc_eye(lx, ey);
        draw_sparkle(canvas, rx, ey, 14 + static_cast<int>(std::lround(3.0f * beat_pulse)), gold);
        canvas.fillEllipse(lx - 18, ey + 24, 13, 6, pink);
        canvas.fillEllipse(rx + 18, ey + 24, 13, 6, pink);
    }

    // Mouth: bounces wide open on every downbeat!
    if (style_idx == 2) {
        const int orx = 18 + static_cast<int>(std::lround(8.0f * beat_pulse));
        const int ory = 22 + static_cast<int>(std::lround(12.0f * beat_pulse));
        canvas.fillEllipse(mx, my + 4, orx, ory, white);
        canvas.fillEllipse(mx, my + 6, std::max(8, orx - 5), std::max(10, ory - 6), pink);
    } else {
        const int mw = 58 + static_cast<int>(std::lround(20.0f * beat_pulse));
        const int mh = 12 + static_cast<int>(std::lround(28.0f * beat_pulse));
        const int rad = std::min(mw, mh) / 2;
        canvas.fillRoundRect(mx - mw / 2, my - mh / 2, mw, mh, rad, white);
        if (mh > 22) {
            canvas.fillRoundRect(mx - mw / 3, my, (mw * 2) / 3, mh / 2 - 2, 6, pink);
        }
    }

    // Subtle connection indicator dot in top-right corner
    const std::uint16_t dot_col =
        usb_connected ? canvas.color565(60, 210, 110) : canvas.color565(220, 160, 40);
    canvas.fillCircle(308, 12, 4, dot_col);
}

void AvatarRenderer::render_expression_popup(M5Canvas& canvas, Expression expr,
                                             std::uint32_t elapsed_ms, std::uint32_t duration_ms)
{
    if (expr == Expression::Neutral || expr == Expression::Sleepy || duration_ms == 0 ||
        elapsed_ms >= duration_ms) {
        return;
    }

    // Smooth pop-in -> gentle breathing hold -> shrink pop-out envelope
    float s = 1.0f;
    constexpr std::uint32_t kPopInPeakMs = 115;
    constexpr std::uint32_t kPopInEndMs = 190;
    constexpr std::uint32_t kPopOutMs = 260;

    if (elapsed_ms < kPopInPeakMs) {
        const float t = static_cast<float>(elapsed_ms) / static_cast<float>(kPopInPeakMs);
        const float ease = 1.0f - (1.0f - t) * (1.0f - t);
        s = 0.40f + 0.72f * ease; // 0.40 -> 1.12
    } else if (elapsed_ms < kPopInEndMs) {
        const float t = static_cast<float>(elapsed_ms - kPopInPeakMs) /
                        static_cast<float>(kPopInEndMs - kPopInPeakMs);
        s = 1.12f - 0.12f * t; // 1.12 -> 1.00
    } else if (duration_ms > kPopOutMs && elapsed_ms > (duration_ms - kPopOutMs)) {
        const float rem = static_cast<float>(duration_ms - elapsed_ms) /
                          static_cast<float>(kPopOutMs);
        s = 0.25f + 0.75f * (rem * rem); // 1.00 -> 0.25
    } else {
        const float phase = static_cast<float>(elapsed_ms - kPopInEndMs) * 0.0075f;
        s = 1.0f + 0.045f * std::sin(phase);
    }

    const int w = canvas.width();
    const int h = canvas.height();
    const int cx = w / 2;
    const int cy = h / 2;

    std::uint16_t accent = canvas.color565(255, 255, 255);
    switch (expr) {
    case Expression::Happy:
        accent = canvas.color565(255, 100, 140);
        break;
    case Expression::Surprised:
        accent = canvas.color565(255, 220, 60);
        break;
    case Expression::Angry:
        accent = canvas.color565(255, 95, 95);
        break;
    case Expression::Sad:
        accent = canvas.color565(115, 190, 255);
        break;
    case Expression::Doubt:
        accent = canvas.color565(130, 215, 255);
        break;
    default:
        return;
    }

    // Translucent dark circular backdrop blended directly onto the RGB565 canvas so the
    // video / privacy mosaic softly peeks through while keeping high icon contrast.
    const int badge_r = std::clamp(static_cast<int>(std::lround(68.0f * s)), 16, 92);
    auto* buf = static_cast<std::uint16_t*>(canvas.getBuffer());
    if (buf != nullptr && w > 0 && h > 0) {
        const int y0 = std::max(0, cy - badge_r);
        const int y1 = std::min(h - 1, cy + badge_r);
        const int r2 = badge_r * badge_r;
        for (int y = y0; y <= y1; ++y) {
            const int dy = y - cy;
            const int dx_max = static_cast<int>(std::sqrt(static_cast<float>(r2 - dy * dy)));
            const int x0 = std::max(0, cx - dx_max);
            const int x1 = std::min(w - 1, cx + dx_max);
            std::uint16_t* row = buf + static_cast<std::size_t>(y) * static_cast<std::size_t>(w);
            for (int x = x0; x <= x1; ++x) {
                const std::uint16_t v = static_cast<std::uint16_t>((row[x] >> 8) | (row[x] << 8));
                const std::uint16_t d = static_cast<std::uint16_t>((v >> 2) & 0x39E7u);
                row[x] = static_cast<std::uint16_t>((d >> 8) | (d << 8));
            }
        }
    }
    canvas.drawCircle(cx, cy, badge_r, accent);
    if (badge_r > 2) {
        canvas.drawCircle(cx, cy, badge_r - 1, accent);
    }

    // Large centered vector expression mark matching Face mode's corner icons
    switch (expr) {
    case Expression::Happy: {
        // Pulsing vector heart mark
        const int hx = cx;
        const int hy = cy - static_cast<int>(std::lround(4.0f * s));
        const float r = 34.0f * s;
        const int lobe_r = std::max(2, static_cast<int>(std::lround(r * 0.56f)));
        const int lobe_dx = std::max(1, static_cast<int>(std::lround(r * 0.52f)));
        const int lobe_dy = static_cast<int>(std::lround(r * 0.25f));
        const int tang_dx = lobe_dx + static_cast<int>(std::lround(lobe_r * 0.72f));
        const int tang_y = hy - lobe_dy + static_cast<int>(std::lround(lobe_r * 0.72f));
        const int tip_y = hy + static_cast<int>(std::lround(r * 1.15f));
        canvas.fillCircle(hx - lobe_dx, hy - lobe_dy, lobe_r, accent);
        canvas.fillCircle(hx + lobe_dx, hy - lobe_dy, lobe_r, accent);
        canvas.fillTriangle(hx - lobe_dx, hy - lobe_dy, hx + lobe_dx, hy - lobe_dy, hx, tip_y,
                            accent);
        canvas.fillTriangle(hx - tang_dx, tang_y, hx + tang_dx, tang_y, hx, tip_y, accent);
        break;
    }
    case Expression::Surprised: {
        // Bold double exclamation mark (`!!`)
        const int dx = std::max(4, static_cast<int>(std::lround(20.0f * s)));
        const int top_y = cy - static_cast<int>(std::lround(34.0f * s));
        const int bot_y = cy + static_cast<int>(std::lround(12.0f * s));
        const int dot_y = cy + static_cast<int>(std::lround(31.0f * s));
        const int top_r = std::max(2, static_cast<int>(std::lround(9.0f * s)));
        const int bot_r = std::max(1, static_cast<int>(std::lround(4.5f * s)));
        const int dot_r = std::max(2, static_cast<int>(std::lround(8.5f * s)));
        for (int bx : {cx - dx, cx + dx}) {
            canvas.fillCircle(bx, top_y, top_r, accent);
            canvas.fillTriangle(bx - top_r, top_y, bx + top_r, top_y, bx - bot_r, bot_y, accent);
            canvas.fillTriangle(bx + top_r, top_y, bx + bot_r, bot_y, bx - bot_r, bot_y, accent);
            canvas.fillCircle(bx, bot_y, bot_r, accent);
            canvas.fillCircle(bx, dot_y, dot_r, accent);
        }
        break;
    }
    case Expression::Angry: {
        // Classic 4-corner manga / Stack-chan anger mark (`💢`): four curved outward-facing
        // corner arcs with rounded tips and an open `+` center (not a `#` hash grid).
        const int arm_c = std::max(10, static_cast<int>(std::lround(36.0f * s)));
        const int r_out = std::max(8, static_cast<int>(std::lround(30.5f * s)));
        const int r_in = std::max(4, static_cast<int>(std::lround(21.5f * s)));
        const int r_mid = (r_out + r_in) / 2;
        const int cap_r = std::max(2, (r_out - r_in) / 2);

        // Top-left corner (arc 0..90 deg around (cx - arm_c, cy - arm_c))
        canvas.fillArc(cx - arm_c, cy - arm_c, r_out, r_in, 0.0f, 90.0f, accent);
        canvas.fillCircle(cx - arm_c + r_mid, cy - arm_c, cap_r, accent);
        canvas.fillCircle(cx - arm_c, cy - arm_c + r_mid, cap_r, accent);

        // Top-right corner (arc 90..180 deg around (cx + arm_c, cy - arm_c))
        canvas.fillArc(cx + arm_c, cy - arm_c, r_out, r_in, 90.0f, 180.0f, accent);
        canvas.fillCircle(cx + arm_c, cy - arm_c + r_mid, cap_r, accent);
        canvas.fillCircle(cx + arm_c - r_mid, cy - arm_c, cap_r, accent);

        // Bottom-right corner (arc 180..270 deg around (cx + arm_c, cy + arm_c))
        canvas.fillArc(cx + arm_c, cy + arm_c, r_out, r_in, 180.0f, 270.0f, accent);
        canvas.fillCircle(cx + arm_c - r_mid, cy + arm_c, cap_r, accent);
        canvas.fillCircle(cx + arm_c, cy + arm_c - r_mid, cap_r, accent);

        // Bottom-left corner (arc 270..360 deg around (cx - arm_c, cy + arm_c))
        canvas.fillArc(cx - arm_c, cy + arm_c, r_out, r_in, 270.0f, 360.0f, accent);
        canvas.fillCircle(cx - arm_c, cy + arm_c - r_mid, cap_r, accent);
        canvas.fillCircle(cx - arm_c + r_mid, cy + arm_c, cap_r, accent);
        break;
    }
    case Expression::Sad: {
        // Classic Stack-chan 3 vertical gloom bars of increasing length (h/2, 3h/4, h)
        const int bar_h = std::max(12, static_cast<int>(std::lround(74.0f * s)));
        const int bar_w = std::max(2, static_cast<int>(std::lround(9.0f * s)));
        const int dx = std::max(6, static_cast<int>(std::lround(26.0f * s)));
        const int top_y = cy - bar_h / 2;
        canvas.fillRect(cx - dx - bar_w / 2, top_y, bar_w, bar_h / 2, accent);
        canvas.fillRect(cx - bar_w / 2, top_y, bar_w, (bar_h * 3) / 4, accent);
        canvas.fillRect(cx + dx - bar_w / 2, top_y, bar_w, bar_h, accent);
        break;
    }
    case Expression::Doubt: {
        // Clean vector question mark (`?`)
        const int qx = cx;
        const int top_cy = cy - static_cast<int>(std::lround(16.0f * s));
        const int outer_r = std::max(6, static_cast<int>(std::lround(26.0f * s)));
        const int inner_r = std::max(3, static_cast<int>(std::lround(14.0f * s)));
        const int stem_w = std::max(3, static_cast<int>(std::lround(12.0f * s)));
        const int cap_r = std::max(2, stem_w / 2);
        const int neck_y = top_cy + static_cast<int>(std::lround(26.0f * s));
        const int stem_h = std::max(4, static_cast<int>(std::lround(16.0f * s)));
        const int dot_y = top_cy + static_cast<int>(std::lround(56.0f * s));
        const int dot_r = std::max(2, static_cast<int>(std::lround(7.5f * s)));

        canvas.fillArc(qx, top_cy, outer_r, inner_r, 185.0f, 50.0f, accent);
        canvas.fillCircle(qx - (outer_r + inner_r) / 2, top_cy - 1, cap_r, accent);
        const int right_x = qx + static_cast<int>(std::lround((outer_r + inner_r) * 0.32f));
        const int right_y = top_cy + static_cast<int>(std::lround((outer_r + inner_r) * 0.38f));
        canvas.fillCircle(right_x, right_y, cap_r, accent);
        canvas.fillTriangle(right_x + cap_r / 2, right_y + cap_r / 2,
                            right_x - cap_r / 2, right_y - cap_r / 2,
                            qx + stem_w / 2, neck_y, accent);
        canvas.fillTriangle(right_x - cap_r / 2, right_y - cap_r / 2,
                            qx + stem_w / 2, neck_y,
                            qx - stem_w / 2, neck_y - cap_r, accent);
        canvas.fillCircle(qx, neck_y, cap_r, accent);
        canvas.fillRoundRect(qx - stem_w / 2, neck_y - cap_r / 2, stem_w, stem_h, cap_r / 2,
                             accent);
        canvas.fillCircle(qx, dot_y, dot_r, accent);
        break;
    }
    default:
        break;
    }
}

} // namespace telepresence
