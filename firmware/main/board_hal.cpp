#include "board_hal.hpp"

#include <M5Unified.h>
#include <array>
#include <esp_log.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

namespace telepresence {

namespace {

constexpr const char* kTag = "board_hal";

// M5 Stack-chan base PY32 IO expander (I2C 0x6F on internal bus)
constexpr std::uint8_t kPy32Addr = 0x6F;
constexpr std::uint32_t kPy32I2cFreq = 100'000;
constexpr std::uint8_t kRegVersion = 0x02;
constexpr std::uint8_t kRegGpioModeLow = 0x03;
constexpr std::uint8_t kRegGpioModeHigh = 0x04;
constexpr std::uint8_t kRegGpioOutLow = 0x05;
constexpr std::uint8_t kRegGpioOutHigh = 0x06;
constexpr std::uint8_t kRegGpioPullUpLow = 0x09;
constexpr std::uint8_t kRegGpioPullUpHigh = 0x0A;
constexpr std::uint8_t kRegGpioPullDownLow = 0x0B;
constexpr std::uint8_t kRegGpioPullDownHigh = 0x0C;
constexpr std::uint8_t kRegLedCfg = 0x24;       // bit[5:0]=count (0..32), bit6=refresh
constexpr std::uint8_t kRegLedRamStart = 0x30;  // 2 bytes/LED RGB565 little-endian [lo, hi]
constexpr std::uint8_t kLedCfgRefreshBit = 1u << 6;
constexpr std::uint8_t kLedCfgCountMask = 0x3F;
constexpr std::uint8_t kPinServoPowerEnable = 0;

} // namespace

bool BoardHal::begin()
{
    auto cfg = M5.config();
    cfg.internal_spk = true;
    cfg.internal_mic = false;
    cfg.internal_imu = false;
    cfg.internal_rtc = false;
    M5.begin(cfg);

    // CoreS3 native landscape orientation (320x240) is rotation 0 in M5GFX >= 0.3.
    M5.Display.setRotation(0);
    M5.Display.setBrightness(200);
    M5.Display.fillScreen(TFT_BLACK);
    ESP_LOGI(kTag, "Display ready: %ldx%ld rot=%d",
             static_cast<long>(M5.Display.width()),
             static_cast<long>(M5.Display.height()),
             static_cast<int>(M5.Display.getRotation()));

    // Configure speaker for UI confirmation tones
    {
        auto spk = M5.Speaker.config();
        spk.task_priority = 4;
        spk.task_pinned_core = 1;
        M5.Speaker.config(spk);
        M5.Speaker.setVolume(128);
    }

    // Probe PY32 IO expander on M5 Stack-chan base (can take ~1s after cold boot)
    has_py32_ = false;
    for (int attempt = 0; attempt < 6; ++attempt) {
        if (probe_py32()) {
            has_py32_ = true;
            break;
        }
        vTaskDelay(pdMS_TO_TICKS(150));
    }

    if (has_py32_) {
        kind_ = BoardKind::M5Base;
        // Configure servo power enable pin and turn ON
        py32_write_bit(kRegGpioModeLow, kRegGpioModeHigh, kPinServoPowerEnable, true);
        py32_write_bit(kRegGpioPullDownLow, kRegGpioPullDownHigh, kPinServoPowerEnable, false);
        py32_write_bit(kRegGpioPullUpLow, kRegGpioPullUpHigh, kPinServoPowerEnable, true);
        set_servo_power(true);
        ESP_LOGI(kTag, "Detected M5Base (PY32 @ 0x%02X), servo power ON", kPy32Addr);
    } else {
        kind_ = BoardKind::TakaoBase;
        ESP_LOGI(kTag, "PY32 not found -> assuming TakaoBase (Port A TX=G2, RX=G1)");
    }

    return true;
}

bool BoardHal::probe_py32()
{
    const std::uint8_t ver = m5::In_I2C.readRegister8(kPy32Addr, kRegVersion, kPy32I2cFreq);
    return (ver != 0x00 && ver != 0xFF);
}

bool BoardHal::py32_write_bit(std::uint8_t reg_l, std::uint8_t reg_h, std::uint8_t pin, bool value)
{
    if (!has_py32_) return false;
    const std::uint8_t reg = (pin < 8) ? reg_l : reg_h;
    const std::uint8_t mask = static_cast<std::uint8_t>(1u << (pin & 0x7));
    const std::uint8_t current = m5::In_I2C.readRegister8(kPy32Addr, reg, kPy32I2cFreq);
    const std::uint8_t next =
        value ? static_cast<std::uint8_t>(current | mask) : static_cast<std::uint8_t>(current & ~mask);
    return m5::In_I2C.writeRegister8(kPy32Addr, reg, next, kPy32I2cFreq);
}

bool BoardHal::set_servo_power(bool on)
{
    if (!has_py32_) return true;
    return py32_write_bit(kRegGpioOutLow, kRegGpioOutHigh, kPinServoPowerEnable, on);
}

ServoBusConfig BoardHal::servo_bus_config() const noexcept
{
    if (kind_ == BoardKind::TakaoBase) {
        return {UART_NUM_1, GPIO_NUM_2, GPIO_NUM_1, 1'000'000u, /*echo_cancel=*/true};
    }
    // M5Base default: UART1 TX=G6, RX=G7, 1Mbps, no half-duplex echo
    return {UART_NUM_1, GPIO_NUM_6, GPIO_NUM_7, 1'000'000u, /*echo_cancel=*/false};
}

std::int8_t BoardHal::read_battery_pct() const
{
    const int lvl = M5.Power.getBatteryLevel();
    if (lvl < 0 || lvl > 100) return -1;
    return static_cast<std::int8_t>(lvl);
}

bool BoardHal::led_init()
{
    if (!has_led_bar()) return true;
    led_count_ = static_cast<std::uint8_t>(kLedCount & kLedCfgCountMask);
    if (!m5::In_I2C.writeRegister8(kPy32Addr, kRegLedCfg, led_count_, kPy32I2cFreq)) {
        ESP_LOGW(kTag, "PY32 LED cfg init failed");
        return false;
    }
    return led_clear();
}

bool BoardHal::led_write_rgb565_le(const std::uint8_t* data, std::size_t count)
{
    if (!has_led_bar()) return true;
    if (data == nullptr || count == 0) return true;
    if (count > kLedCount) count = kLedCount;

    // 2 I2C transactions total (RAM burst + single cached count|bit6 latch) to keep
    // m5::In_I2C bus traffic minimal and avoid RMW contention.
    const bool ram_ok =
        m5::In_I2C.writeRegister(kPy32Addr, kRegLedRamStart, data, count * 2, kPy32I2cFreq);
    if (!ram_ok) {
        return false;
    }
    return m5::In_I2C.writeRegister8(
        kPy32Addr, kRegLedCfg, static_cast<std::uint8_t>(led_count_ | kLedCfgRefreshBit),
        kPy32I2cFreq);
}

bool BoardHal::led_clear()
{
    if (!has_led_bar()) return true;
    std::array<std::uint8_t, kLedCount * 2> zeros{};
    return led_write_rgb565_le(zeros.data(), kLedCount);
}

} // namespace telepresence
