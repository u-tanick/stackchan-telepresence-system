#include <M5Unified.h>
#include <esp_log.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

#include "board_hal.hpp"
#include "camera_capture.hpp"
#include "display_task.hpp"
#include "protocol.hpp"
#include "scs_servo.hpp"
#include "shared_state.hpp"

namespace {

constexpr const char* kTag = "app_main";

telepresence::SharedState g_state;
telepresence::BoardHal g_board;
telepresence::CameraCapture g_camera;
telepresence::Protocol g_proto;
telepresence::ServoTaskArgs g_servo_args;
telepresence::DisplayTaskArgs g_display_args;

} // namespace

extern "C" void app_main()
{
    // 1. Initialize M5Stack CoreS3 + auto-detect M5Base/TakaoBase + power servos
    g_board.begin();
    g_state.board_kind.store(static_cast<std::uint8_t>(g_board.kind()), std::memory_order_relaxed);

    // 2. Initialize GC0308 built-in camera BEFORE starting display/touch tasks
    //    so SCCB initialization on G11/G12 never contends with M5.Touch polling.
    const bool cam_ok = g_camera.begin();
    g_state.camera_ok.store(cam_ok, std::memory_order_relaxed);

    // 3. Install USB-Serial/JTAG binary protocol & redirect ESP_LOG into MSG_LOG
    if (!g_proto.begin(&g_state)) {
        ESP_LOGE(kTag, "USB-Serial/JTAG protocol init failed");
    }

    // 4. Start subsystems
    g_servo_args.bus_cfg = g_board.servo_bus_config();
    g_servo_args.state = &g_state;
    telepresence::start_servo_task(&g_servo_args);

    g_display_args.board = &g_board;
    g_display_args.state = &g_state;
    telepresence::start_display_task(&g_display_args);

    g_proto.start_task();

    if (cam_ok) {
        g_camera.start_task(&g_state, &g_proto);
    }

    // Short startup chime so user knows telepresence firmware is ready
    M5.Speaker.tone(523.25f, 80);
    vTaskDelay(pdMS_TO_TICKS(100));
    M5.Speaker.tone(783.99f, 100);

    ESP_LOGI(kTag, "stackchan-telepresence ready (board=%u cam=%d)",
             static_cast<unsigned>(g_board.kind()), cam_ok ? 1 : 0);

    for (;;) {
        vTaskDelay(pdMS_TO_TICKS(5000));
    }
}
