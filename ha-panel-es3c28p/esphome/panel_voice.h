// Голос помічника: коротка назва на панелі ↔ назва конвеєра HA (select.panel_ha_assistant). «preferred» = Поліна (07.11).
#pragma once
#include <string>

namespace panel_voice {

struct Pair { const char *brief; const char *full; };
// 08.11: один голос для всього (HA tools/voices.py, автомат voice_unify): Piper з вибору прибрано (власник їх відкинув,
// синтез 25–55 с), додано Google (Перекладач, жіночий). Конвеєри Piper у HA лишились — панель їх просто не пропонує.
static const Pair PAIRS[] = {
    {"Поліна", "Поліна (Edge, укр., найкраща якість)"}, {"Остап", "Остап (Edge, укр.)"}, {"Google", "Google (укр.)"},
};

inline std::string full_name(const std::string &brief) {
  for (const auto &p : PAIRS) if (brief == p.brief) return p.full;
  return PAIRS[0].full;
}
inline std::string short_name(const std::string &full) {
  if (full == "preferred") return PAIRS[0].brief;
  for (const auto &p : PAIRS) if (full == p.full) return p.brief;
  return "";
}

}  // namespace panel_voice
