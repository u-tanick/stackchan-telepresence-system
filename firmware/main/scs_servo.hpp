#pragma once

#include <cstdint>

#include "board_hal.hpp"
#include "shared_state.hpp"

namespace telepresence {

struct ServoTaskArgs {
    ServoBusConfig bus_cfg;
    SharedState* state = nullptr;
};

void start_servo_task(ServoTaskArgs* args);

} // namespace telepresence
