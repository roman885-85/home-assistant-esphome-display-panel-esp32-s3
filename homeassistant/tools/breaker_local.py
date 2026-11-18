# -*- coding: utf-8 -*-
"""Автомат на вводі через Tuya Local (з 03.11.2026) замість хмари Tuya.

  /usr/bin/python3 breaker_local.py names     — назви й адреси сутностей, небезпечне вимкнути, приховати від голосу
  /usr/bin/python3 breaker_local.py backup    — копія статистики лічильників у backups/
  /usr/bin/python3 breaker_local.py merge     — історія хмарного лічильника → sensor.grid_import_energy (див. нижче)
  /usr/bin/python3 breaker_local.py cloud-off — вимкнути хмарний пристрій «Головний автомат» (не видаляючи)

Небезпечні елементи автомата вимикаються в HA (увімкнути назад — Налаштування → Сутності):
  перевірка ПЗВ (вимикає автомат = квартира без світла), скидання й обнулення лічильника (ламає «Енергію»),
  передоплата й баланс (у режимі передоплати автомат сам вимикається, коли баланс 0).
Головний вимикач і решта — не для голосового помічника: випадкове «вимкни» знеструмило б квартиру."""
import json, os, sys, time, datetime
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ha_ws import HA

LOCAL_DEV = "181c5108b1bfe39332262bab5cb7fa7b"   # Tuya Local, TOMPD-63LW/63SW
CLOUD_DEV = "e128a1607c334fa19f66cdc1d2705872"   # хмара Tuya
RENAME = [  # стара адреса, нова адреса, назва
    ("switch.breaker", "switch.breaker", "Головний автомат"),
    ("sensor.breaker_zhivlennia", "sensor.breaker_power", "Автомат: потужність"),
    ("sensor.breaker_energiia", "sensor.breaker_energy", "Автомат: лічильник"),
    ("sensor.breaker_napruga", "sensor.breaker_voltage", "Автомат: напруга"),
    ("sensor.breaker_strum", "sensor.breaker_current", "Автомат: струм"),
    ("sensor.breaker_strum_vitoku", "sensor.breaker_leakage_current", "Автомат: струм витоку"),
    ("sensor.breaker_koefitsiient_potuzhnosti", "sensor.breaker_power_factor", "Автомат: коефіцієнт потужності"),
    ("sensor.breaker_chastota", "sensor.breaker_frequency", "Автомат: частота"),
    ("binary_sensor.breaker_problema", "binary_sensor.breaker_problem", "Автомат: несправність"),
    ("button.breaker_refresh_sensors", "button.breaker_refresh_sensors", "Автомат: оновити дані"),
]
DISABLE = ["button.breaker_earth_leak_test", "button.breaker_energy_reset", "button.breaker_clear_energy",
           "switch.breaker_prepayment", "sensor.breaker_balance_energy", "number.breaker_charge_energy",
           # у живому режимі (breaker_keep_live) автомат шле дані кожні 2 с, і кожна сутність з атрибутом phase_a дає
           # рядок у базі (~30 за хвилину). Напругу й струм видно й так — сторінка «Електрика» розбирає сирі дані (phase_a
           # перемикача, tools/breaker_jinja.py): вимкнено, щоб база не росла. 16.11 (Т164, власник: «если данные пакетником
           # отдаются они также должны быть отображены»): коефіцієнт потужності й частоту — увімкнено (phase_a в них немає,
           # рядок — лише коли значення змінилось; перевірити приріст бази, коли автомат знову буде на зв'язку).
           "sensor.breaker_current", "sensor.breaker_voltage"]
NO_VOICE = ["switch.breaker", "switch.breaker_prepayment", "button.breaker_earth_leak_test", "button.breaker_energy_reset",
            "button.breaker_clear_energy", "button.breaker_refresh_sensors", "number.breaker_charge_energy",
            "switch.breaker_switch"]
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def ok(r, what):
    print(("✓ " if r.get("success") else "✗ ") + what + ("" if r.get("success") else "  " + json.dumps(r.get("error"), ensure_ascii=False)))
    return r.get("success")

def names(ha):
    reg = {e["entity_id"]: e for e in ha.call({"type": "config/entity_registry/list"})["result"]}
    for old, new, name in RENAME:
        if old not in reg and new in reg:
            old = new
        if old not in reg:
            print("— немає", old); continue
        msg = {"type": "config/entity_registry/update", "entity_id": old, "name": name}
        if new != old:
            msg["new_entity_id"] = new
        ok(ha.call(msg), "%s → %s «%s»" % (old, new, name))
    for eid in DISABLE:
        if eid in reg and reg[eid].get("disabled_by") is None:
            ok(ha.call({"type": "config/entity_registry/update", "entity_id": eid, "disabled_by": "user"}), "вимкнено " + eid)
    ok(ha.call({"type": "config/device_registry/update", "device_id": LOCAL_DEV, "name_by_user": "Головний автомат"}),
       "пристрій Tuya Local → «Головний автомат»")
    ok(ha.call({"type": "config/device_registry/update", "device_id": CLOUD_DEV, "name_by_user": "Головний автомат (хмара Tuya, не діє)"}),
       "хмарний пристрій перейменовано")
    ok(ha.call({"type": "homeassistant/expose_entity", "assistants": ["conversation"], "entity_ids": NO_VOICE,
                "should_expose": False}), "приховано від голосового помічника: " + ", ".join(NO_VOICE))

def stats(ha, ids, period, start="2020-01-01T00:00:00Z"):
    return ha.call({"type": "recorder/statistics_during_period", "start_time": start, "statistic_ids": ids,
                    "period": period, "types": ["state", "sum"]})["result"]

def backup(ha):
    ids = ["sensor.breaker_total_energy", "sensor.breaker_energy", "sensor.grid_import_energy"]
    out = {"hour": stats(ha, ids, "hour"), "5minute": stats(ha, ids, "5minute"),
           "meta": ha.call({"type": "recorder/get_statistics_metadata", "statistic_ids": ids})["result"]}
    fn = os.path.join(HERE, "backups", "breaker-stats-%s.json" % time.strftime("%Y%m%d-%H%M%S"))
    json.dump(out, open(fn, "w"), ensure_ascii=False)
    print("копія:", fn, {p: {k: len(v) for k, v in out[p].items()} for p in ("hour", "5minute")})
    return out

def iso(ms):
    return datetime.datetime.fromtimestamp(ms / 1000, datetime.timezone.utc).isoformat()

def merge(ha):
    """Історія хмарного лічильника (sensor.breaker_total_energy) → sensor.grid_import_energy, щоб «Енергія» йшла
    без розриву. Хмара застигла о 16:45:34 UTC (9426,74), Tuya Local почав о 20:42:18 UTC (9431,59): 4,85 кВт·год між
    ними розкладено рівномірно за часом (сума точна, розподіл за годинами — оцінка). Рядки нового датчика від його
    першого запису зсуваються на суму хмарної історії (recorder/adjust_sum_statistics)."""
    b = backup(ha)
    cloud = b["hour"].get("sensor.breaker_total_energy", [])
    new = stats(ha, ["sensor.grid_import_energy"], "5minute").get("sensor.grid_import_energy", [])
    newh = stats(ha, ["sensor.grid_import_energy"], "hour").get("sensor.grid_import_energy", [])
    if not new:
        sys.exit("у sensor.grid_import_energy ще немає статистики — зачекати 5 хв")
    t_first = (newh or new)[0]["start"]                     # перша година (або 5 хв) нового датчика
    t_hour0 = t_first - t_first % 3600000                   # початок цієї години
    if any(r["sum"] > 1000 for r in newh + new):
        sys.exit("схоже, вже перенесено (сума > 1000) — нічого не роблю")
    # де застигла хмара і з чого почав новий лічильник
    T_A = datetime.datetime(2026, 11, 3, 16, 45, 34, tzinfo=datetime.timezone.utc).timestamp()
    T_B = datetime.datetime(2026, 11, 3, 20, 42, 18, tzinfo=datetime.timezone.utc).timestamp()
    X_A, X_B = 9426.74, 9431.59
    G = X_B - X_A
    def gap_until(t):                                       # частка розриву, спожита до моменту t (с)
        return G * min(max(t - T_A, 0), T_B - T_A) / (T_B - T_A)
    rows = []
    for r in cloud:
        if r["start"] >= t_hour0:
            break
        end = r["start"] / 1000 + 3600
        g = gap_until(end)
        rows.append({"start": iso(r["start"]), "state": round(r["state"] + g, 3), "sum": round(r["sum"] + g, 3)})
    last = rows[-1]
    print("імпорт: %d годин, %s … %s; остання сума %.3f, стан %.3f" % (len(rows), rows[0]["start"], last["start"], last["sum"], last["state"]))
    meta = {"has_mean": False, "mean_type": 0, "has_sum": True, "name": None, "source": "recorder",
            "statistic_id": "sensor.grid_import_energy", "unit_of_measurement": "kWh", "unit_class": "energy"}
    for i in range(0, len(rows), 2000):
        if not ok(ha.call({"type": "recorder/import_statistics", "metadata": meta, "stats": rows[i:i + 2000]}),
                  "імпорт рядків %d–%d" % (i, i + len(rows[i:i + 2000]) - 1)):
            sys.exit(1)
    # новий датчик: його сума від 0 з першого стану (X_B); має бути: сума хмари на T_B + розрив
    target0 = cloud_sum_at(cloud, T_A) + G
    first_state = new[0]["state"] - new[0]["sum"]           # стан, від якого новий датчик рахує суму
    A = target0 + (first_state - X_B)
    print("зсув сум нового датчика від %s: %+.3f кВт·год" % (iso(t_hour0), A))
    time.sleep(3)
    ok(ha.call({"type": "recorder/adjust_sum_statistics", "statistic_id": "sensor.grid_import_energy",
                "start_time": iso(t_hour0), "adjustment": round(A, 3), "adjustment_unit_of_measurement": "kWh"}), "зсув сум")

def cloud_sum_at(cloud, t):
    s = None
    for r in cloud:
        if r["start"] / 1000 + 3600 <= t + 1:
            s = r["sum"]
    # година, у якій застигла хмара (16:00–17:00), уже містить її останнє значення — беремо її суму
    for r in cloud:
        if r["start"] / 1000 <= t < r["start"] / 1000 + 3600:
            s = r["sum"]
    return s

def cloud_off(ha):
    ok(ha.call({"type": "config/device_registry/update", "device_id": CLOUD_DEV, "disabled_by": "user"}),
       "хмарний пристрій вимкнено (увімкнути: Пристрої → «Головний автомат (хмара Tuya, не діє)» → Увімкнути)")

if __name__ == "__main__":
    ha = HA()
    {"names": names, "backup": backup, "merge": merge, "cloud-off": cloud_off}[sys.argv[1]](ha)
