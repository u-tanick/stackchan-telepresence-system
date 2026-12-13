#pragma once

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
    bool begin();
    BoardKind kind() const noexcept { return kind_; }
    ServoBusConfig servo_bus_config() const noexcept;
    bool set_servo_power(bool on);
    std::int8_t read_battery_pct() const;

private:
    bool probe_py32();
    bool py32_write_bit(std::uint8_t reg_l, std::uint8_t reg_h, std::uint8_t pin, bool value);

    BoardKind kind_ = BoardKind::Unknown;
    bool has_py32_ = false;
};

} // namespace telepresence
