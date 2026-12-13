idf_component_register(
    SRCS
        "app_main.cpp"
        "board_hal.cpp"
        "scs_servo.cpp"
        "camera_capture.cpp"
        "avatar_renderer.cpp"
        "display_task.cpp"
        "protocol.cpp"
    INCLUDE_DIRS "."
    REQUIRES
        driver
        esp_timer
        freertos
        esp_psram
        m5unified
        esp32-camera
)
target_compile_features(${COMPONENT_LIB} PUBLIC cxx_std_20)
