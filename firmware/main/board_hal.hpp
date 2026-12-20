#pragma once

#include <cstddef>
#include <cstdint>
#include <driver/gpio.h>
#include <driver/uart.h>

#include "shared_state.hpp"

namespace telepresence {

struct ServoBusConfig {
    uart_port_t uart = UART_NUM_1;
    gpio_num_t tx = GPIO_NUM_6;
    gpio_num_t rx = GPIO_NUM_7;
    std::uint32_t baud = 1'000'000;
    bool echo_cancel = false;
};

class BoardHal {
public:
    static constexpr std::size_t kLedCount = 12;

    bool begin();
    BoardKind kind() const noexcept { return kind_; }
    bool has_led_bar() const noexcept { return has_py32_ && kind_ == BoardKind::M5Base; }
    ServoBusConfig servo_bus_config() const noexcept;
    bool set_servo_power(bool on);
    std::int8_t read_battery_pct() const;

    // PY32 RGB LED bar & servo-power helpers — call exclusively from display_task (the sole
    // runtime m5::In_I2C user) to avoid lgfx I2C mutex contention. Graceful no-op on TakaoBase.
    bool led_init();
    bool ensure_py32_ready();
    bool led_write_rgb565_le(const std::uint8_t* data, std::size_t count);
    bool led_clear();

    static void pack_rgb565_le(std::uint8_t* out, std::uint8_t r, std::uint8_t g,
                               std::uint8_t b) noexcept
    {
        const std::uint16_t v =
            static_cast<std::uint16_t>(((r & 0xF8u) << 8) | ((g & 0xFCu) << 3) | (b >> 3));
        out[0] = static_cast<std::uint8_t>(v & 0xFFu);        // lo: GGG BBBBB
        out[1] = static_cast<std::uint8_t>((v >> 8) & 0xFFu); // hi: RRRRR GGG
    }

private:
    bool probe_py32();
    bool py32_write_bit(std::uint8_t reg_l, std::uint8_t reg_h, std::uint8_t pin, bool value);

    BoardKind kind_ = BoardKind::Unknown;
    bool has_py32_ = false;
    std::uint8_t led_count_ = static_cast<std::uint8_t>(kLedCount);
};

} // namespace telepresence
