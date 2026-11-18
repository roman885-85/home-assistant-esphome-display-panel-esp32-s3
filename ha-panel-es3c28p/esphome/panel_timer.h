// Таймер із HA (timer.taimer_paneli) на панелі: час закінчення приходить рядком ISO («2026-11-07T08:25:00+00:00»),
// лишок рахується від годинника HA. Підключається через `esphome: includes:` (07.11, Т25).
#pragma once
#include <cstdio>
#include <cstdint>
#include <cstring>
#include <string>

namespace panel_timer {

// секунди UNIX з ISO-рядка; 0 — рядок не розібрано
inline int64_t iso_to_epoch(const std::string &s) {
  int y, mo, d, h, mi, sec, oh = 0, om = 0;
  // HA віддає атрибут-дату рядком «2026-11-07 08:57:53+00:00» (пробіл) або ISO з «T» — приймати обидва (10:57: з «T» не розбиралось)
  if (sscanf(s.c_str(), "%d-%d-%d%*c%d:%d:%d", &y, &mo, &d, &h, &mi, &sec) != 6) return 0;
  const char *z = strpbrk(s.c_str() + 19, "+-Z");
  int sign = 1;
  if (z != nullptr && *z != 'Z') {
    if (*z == '-') sign = -1;
    sscanf(z + 1, "%d:%d", &oh, &om);
  }
  // дні від 1970-01-01 (алгоритм Говарда Гіннанта)
  int yy = y - (mo <= 2);
  int era = (yy >= 0 ? yy : yy - 399) / 400;
  unsigned yoe = yy - era * 400;
  unsigned doy = (153 * (mo + (mo > 2 ? -3 : 9)) + 2) / 5 + d - 1;
  unsigned doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
  int64_t days = (int64_t) era * 146097 + (int64_t) doe - 719468;
  return days * 86400 + h * 3600 + mi * 60 + sec - sign * (oh * 3600 + om * 60);
}

// «4:59» / «1:02:03»
inline std::string fmt_left(int64_t s) {
  if (s < 0) s = 0;
  char b[16];
  if (s >= 3600) snprintf(b, sizeof b, "%lld:%02lld:%02lld", (long long) (s / 3600), (long long) (s / 60 % 60), (long long) (s % 60));
  else snprintf(b, sizeof b, "%lld:%02lld", (long long) (s / 60), (long long) (s % 60));
  return b;
}

}  // namespace panel_timer
