#pragma once
// 16.11.2026 (Т158, власник: «ассистент не реагирует на команду СТОП»): хто скільки бере процесора. Розпізнавач слова під
// час оголошення отримував у 5–10 разів менше, ніж треба (замір «ww diag 1»: 16–49 кроків із 200 за 2 с) — тут видно,
// які задачі тоді займають ядра. Лічильники часу задач FreeRTOS (CONFIG_FREERTOS_GENERATE_RUN_TIME_STATS, мікросекунди
// esp_timer): дві вибірки — консоль «cpu N» (script cpu_sample), у журнал: % одного ядра за N с, пріоритет, ядро.
#include <algorithm>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include "esphome/core/log.h"

namespace panel_cpu {

struct Row {
  TaskHandle_t h;
  char name[16];
  uint32_t rt;
  unsigned prio;
};

inline std::vector<Row> &first() {
  static std::vector<Row> v;
  return v;
}
inline uint32_t &t_first() {
  static uint32_t t = 0;
  return t;
}

inline std::vector<Row> take() {
  std::vector<Row> out;
#if (configUSE_TRACE_FACILITY == 1) && (configGENERATE_RUN_TIME_STATS == 1)
  std::vector<TaskStatus_t> st(uxTaskGetNumberOfTasks() + 4);
  configRUN_TIME_COUNTER_TYPE total = 0;
  const UBaseType_t got = uxTaskGetSystemState(st.data(), (UBaseType_t) st.size(), &total);
  out.reserve(got);
  for (UBaseType_t i = 0; i < got; i++) {
    Row r{};
    r.h = st[i].xHandle;
    strncpy(r.name, st[i].pcTaskName, sizeof r.name - 1);
    r.rt = (uint32_t) st[i].ulRunTimeCounter;
    r.prio = (unsigned) st[i].uxCurrentPriority;
    out.push_back(r);
  }
#endif
  return out;
}

inline void start() {
  first() = take();
  t_first() = (uint32_t) esp_timer_get_time();
}

// % одного ядра за час між start() і report(); IDLE0/IDLE1 — вільний час ядер
inline void report() {
  const std::vector<Row> now = take();
  const uint32_t dt = (uint32_t) esp_timer_get_time() - t_first();
  if (dt == 0 || first().empty() || now.empty()) {
    ESP_LOGW("cpu", "немає вибірки (лічильники задач вимкнені?)");
    return;
  }
  struct D {
    const Row *r;
    uint32_t d;
  };
  std::vector<D> ds;
  for (const auto &r : now) {
    uint32_t p = 0;
    for (const auto &q : first())
      if (q.h == r.h) {
        p = q.rt;
        break;
      }
    ds.push_back({&r, r.rt - p});
  }
  std::sort(ds.begin(), ds.end(), [](const D &a, const D &b) { return a.d > b.d; });
  std::string s;
  char b[64];
  for (size_t i = 0; i < ds.size() && i < 16; i++) {
    const Row &r = *ds[i].r;
    const BaseType_t core = xTaskGetCoreID(r.h);
    snprintf(b, sizeof b, "%s %u%% (p%u/%s) ", r.name, (unsigned) ((uint64_t) ds[i].d * 100u / dt), r.prio,
             core == tskNO_AFFINITY ? "*" : (core == 0 ? "0" : "1"));
    s += b;
  }
  ESP_LOGI("cpu", "за %u мс, %% одного ядра: %s", (unsigned) (dt / 1000), s.c_str());
}

}  // namespace panel_cpu
