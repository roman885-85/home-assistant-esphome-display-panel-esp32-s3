#pragma once
#include <chrono>
static inline long long esp_timer_get_time(){ return std::chrono::duration_cast<std::chrono::microseconds>(std::chrono::steady_clock::now().time_since_epoch()).count(); }
