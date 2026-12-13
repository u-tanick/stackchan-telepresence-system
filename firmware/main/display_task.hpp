#pragma once

#include "board_hal.hpp"
#include "shared_state.hpp"

namespace telepresence {

struct DisplayTaskArgs {
    BoardHal* board = nullptr;
    SharedState* state = nullptr;
};

void start_display_task(DisplayTaskArgs* args);

} // namespace telepresence
