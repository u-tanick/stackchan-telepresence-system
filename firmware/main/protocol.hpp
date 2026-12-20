#pragma once

#include <cstddef>
#include <cstdint>
#include <mutex>

#include "shared_state.hpp"

namespace telepresence {

enum class MsgType : std::uint8_t {
    // PC -> CoreS3
    Ping = 0x01,
    Hello = 0x02,
    ServoMove = 0x10,
    ServoConfig = 0x11,
    SetMode = 0x20,
    LipSync = 0x21,
    VideoFrame = 0x22,
    ExpressionPopup = 0x23,
    CameraCtrl = 0x30,
    Beep = 0x31,
    LedCtrl = 0x32,
    DanceCtrl = 0x33,
    VolumeCtrl = 0x34,

    // CoreS3 -> PC
    Pong = 0x81,
    State = 0x82,
    CameraFrame = 0x90,
    ModeChanged = 0x91,
    Log = 0x92,
};

class Protocol {
public:
    bool begin(SharedState* state);
    void start_task();

    bool send_frame(MsgType type, const std::uint8_t* payload, std::size_t len,
                    std::uint8_t flags = 0);
    bool send_state();
    bool send_mode_changed(DisplayMode mode, std::uint8_t source);

    static std::uint16_t crc16_ccitt(const std::uint8_t* data, std::size_t len) noexcept;

private:
    void rx_task_loop();
    void dispatch_frame(std::uint8_t type, std::uint8_t flags, std::uint16_t seq,
                        const std::uint8_t* payload, std::size_t len);
    bool write_all(const std::uint8_t* data, std::size_t len);

    SharedState* state_ = nullptr;
    std::mutex tx_mutex_;
    std::uint16_t tx_seq_ = 0;
    bool driver_installed_ = false;
};

} // namespace telepresence
