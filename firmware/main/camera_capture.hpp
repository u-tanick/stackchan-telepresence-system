#pragma once

#include "shared_state.hpp"

namespace telepresence {

class Protocol;

class CameraCapture {
public:
    bool begin();
    void start_task(SharedState* state, Protocol* proto);
    bool initialized() const noexcept { return initialized_; }

private:
    bool initialized_ = false;
};

} // namespace telepresence
