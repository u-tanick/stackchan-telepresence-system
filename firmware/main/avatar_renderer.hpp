#pragma once

#include <M5GFX.h>
#include <cstdint>

#include "shared_state.hpp"

namespace telepresence {

class AvatarRenderer {
public:
    void render(M5Canvas& canvas, std::uint32_t now_ms, float target_mouth_open,
                Expression expr, float gaze_x, float gaze_y, bool usb_connected);
    void render_dance(M5Canvas& canvas, std::uint32_t now_ms, std::uint32_t dance_elapsed_ms,
                      bool usb_connected);
    static void render_expression_popup(M5Canvas& canvas, Expression expr,
                                        std::uint32_t elapsed_ms, std::uint32_t duration_ms);

private:
    float smooth_mouth_ = 0.0f;
    float smooth_gaze_x_ = 0.0f;
    float smooth_gaze_y_ = 0.0f;

    std::uint32_t next_blink_ms_ = 2500;
    std::uint32_t blink_start_ms_ = 0;
    bool blinking_ = false;
    std::uint32_t rng_state_ = 0x12345678u;

    std::uint32_t next_rand();
};

} // namespace telepresence
