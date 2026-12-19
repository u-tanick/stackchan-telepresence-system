#include "camera_capture.hpp"

#include <M5Unified.h>
#include <cstdlib>
#include <cstring>
#include <esp_camera.h>
#include <esp_heap_caps.h>
#include <esp_log.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <img_converters.h>
#include <vector>

#include "protocol.hpp"

namespace telepresence {

namespace {

constexpr const char* kTag = "camera";

// M5Stack CoreS3 GC0308 DVP pinout (from M5CoreS3 schematic / stackchan-idf)
constexpr int kPinPwdn  = -1;
constexpr int kPinReset = -1;
constexpr int kPinXclk  = -1; // dedicated oscillator on CoreS3 mainboard
constexpr int kPinSiod  = 12; // shared with m5::In_I2C SDA
constexpr int kPinSioc  = 11; // shared with m5::In_I2C SCL
constexpr int kPinD0    = 39;
constexpr int kPinD1    = 40;
constexpr int kPinD2    = 41;
constexpr int kPinD3    = 42;
constexpr int kPinD4    = 15;
constexpr int kPinD5    = 16;
constexpr int kPinD6    = 48;
constexpr int kPinD7    = 47;
constexpr int kPinVsync = 46;
constexpr int kPinHref  = 38;
constexpr int kPinPclk  = 45;

struct CameraTaskArgs {
    SharedState* state = nullptr;
    Protocol* proto = nullptr;
};

CameraTaskArgs g_cam_args;

void camera_task_entry(void* arg)
{
    auto& args = *static_cast<CameraTaskArgs*>(arg);
    SharedState* st = args.state;
    Protocol* proto = args.proto;

    std::vector<std::uint8_t> payload;
    payload.reserve(24 * 1024);

    for (;;) {
        const std::uint32_t now = static_cast<std::uint32_t>(esp_timer_get_time() / 1000ULL);
        const std::uint32_t last_rx = st->last_pc_rx_ms.load(std::memory_order_relaxed);
        const bool pc_alive = (last_rx != 0) && ((now - last_rx) < 15000u);

        if (!st->camera_enabled.load(std::memory_order_relaxed) || !pc_alive) {
            vTaskDelay(pdMS_TO_TICKS(100));
            continue;
        }

        const std::uint8_t fps_max = st->camera_fps_max.load(std::memory_order_relaxed);
        const std::uint32_t period_ms = (fps_max > 0) ? (1000u / fps_max) : 125u;
        const std::uint32_t t0 = now;

        camera_fb_t* fb = esp_camera_fb_get();
        if (fb == nullptr) {
            vTaskDelay(pdMS_TO_TICKS(50));
            continue;
        }

        std::uint8_t quality = st->camera_quality.load(std::memory_order_relaxed);
        if (quality < 10) quality = 10;
        if (quality > 95) quality = 95;

        std::uint8_t* jpg_buf = nullptr;
        std::size_t jpg_len = 0;
        const bool ok = frame2jpg(fb, quality, &jpg_buf, &jpg_len);
        const std::uint16_t w = static_cast<std::uint16_t>(fb->width);
        const std::uint16_t h = static_cast<std::uint16_t>(fb->height);
        esp_camera_fb_return(fb);

        if (ok && jpg_buf != nullptr && jpg_len > 0) {
            payload.resize(4 + jpg_len);
            payload[0] = static_cast<std::uint8_t>(w & 0xFF);
            payload[1] = static_cast<std::uint8_t>((w >> 8) & 0xFF);
            payload[2] = static_cast<std::uint8_t>(h & 0xFF);
            payload[3] = static_cast<std::uint8_t>((h >> 8) & 0xFF);
            std::memcpy(payload.data() + 4, jpg_buf, jpg_len);
            std::free(jpg_buf);

            proto->send_frame(MsgType::CameraFrame, payload.data(), payload.size());
        } else if (jpg_buf != nullptr) {
            std::free(jpg_buf);
        }

        const std::uint32_t elapsed =
            static_cast<std::uint32_t>(esp_timer_get_time() / 1000ULL) - t0;
        if (elapsed < period_ms) {
            vTaskDelay(pdMS_TO_TICKS(period_ms - elapsed));
        } else {
            vTaskDelay(pdMS_TO_TICKS(5));
        }
    }
}

} // namespace

bool CameraCapture::begin()
{
    if (initialized_) return true;

    // Release M5Unified's internal I2C before esp32-camera initializes SCCB on G11/G12.
    // M5.In_I2C automatically re-initializes on subsequent access (e.g. Touch).
    m5::In_I2C.release();

    camera_config_t cfg = {};
    cfg.pin_pwdn = kPinPwdn;
    cfg.pin_reset = kPinReset;
    cfg.pin_xclk = kPinXclk;
    cfg.pin_sccb_sda = kPinSiod;
    cfg.pin_sccb_scl = kPinSioc;
    cfg.pin_d7 = kPinD7;
    cfg.pin_d6 = kPinD6;
    cfg.pin_d5 = kPinD5;
    cfg.pin_d4 = kPinD4;
    cfg.pin_d3 = kPinD3;
    cfg.pin_d2 = kPinD2;
    cfg.pin_d1 = kPinD1;
    cfg.pin_d0 = kPinD0;
    cfg.pin_vsync = kPinVsync;
    cfg.pin_href = kPinHref;
    cfg.pin_pclk = kPinPclk;

    cfg.xclk_freq_hz = 20'000'000;
    cfg.ledc_timer = LEDC_TIMER_0;
    cfg.ledc_channel = LEDC_CHANNEL_0;
    cfg.sccb_i2c_port = -1;

    cfg.pixel_format = PIXFORMAT_RGB565;
    cfg.frame_size = FRAMESIZE_QVGA; // 320x240
    cfg.jpeg_quality = 15;
    cfg.fb_count = 1;
    cfg.fb_location = CAMERA_FB_IN_PSRAM;
    cfg.grab_mode = CAMERA_GRAB_LATEST;

    const esp_err_t err = esp_camera_init(&cfg);
    if (err != ESP_OK) {
        ESP_LOGW(kTag, "esp_camera_init failed: 0x%x (CoreS3 SE or no camera?)",
                 static_cast<unsigned>(err));
        return false;
    }

    if (xTaskGetHandle("cam_task") == nullptr) {
        ESP_LOGE(kTag, "cam_task missing after init");
        esp_camera_deinit();
        return false;
    }

    // Re-attach M5GFX internal I2C as a foreign bus over sccb-ng's I2C_NUM_1
    // so M5.Touch / AXP2101 share GPIO11/12 without reconfiguring pins.
    m5::In_I2C.begin();

    // Re-set vertical flip / mirror if needed for upright CoreS3 orientation
    if (sensor_t* s = esp_camera_sensor_get(); s != nullptr) {
        s->set_vflip(s, 0);
        s->set_hmirror(s, 0);
    }

    initialized_ = true;
    ESP_LOGI(kTag, "GC0308 initialized (320x240 RGB565 -> JPEG)");
    return true;
}

void CameraCapture::start_task(SharedState* state, Protocol* proto)
{
    if (!initialized_) return;
    g_cam_args.state = state;
    g_cam_args.proto = proto;
    xTaskCreatePinnedToCore(camera_task_entry, "cam_stream", 6144, &g_cam_args, 3, nullptr, 0);
}

} // namespace telepresence
