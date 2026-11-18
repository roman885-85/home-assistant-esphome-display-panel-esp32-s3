# -*- coding: utf-8 -*-
"""Українські назви програм пральної машини Haier HW100-B14959U1 (hOn). Ключ = код програми."""
NAMES = {
 "hqd_20_degrees": "20 °C", "hqd_allergy": "Антиалергія", "hqd_autoclean": "Самоочищення барабана", "hqd_babycare": "Дитячі речі",
 "hqd_checkup": "Перевірка машини", "hqd_cottons": "Бавовна", "hqd_delicate_cradle": "Делікатне (колиска)", "hqd_duvet": "Ковдри",
 "hqd_eco_40_60_degrees": "Еко 40–60", "hqd_handwash_wool": "Ручне / вовна", "hqd_mix": "Змішані тканини", "hqd_quick_15": "Швидке 15 хв",
 "hqd_quick_wash_57": "Швидке 57 хв", "hqd_refresh": "Освіження", "hqd_rinse": "Полоскання", "hqd_shirts": "Сорочки",
 "hqd_smart": "Smart (автоматично)", "hqd_spin": "Віджим", "hqd_sport": "Спорт", "hqd_synthetic_and_coloured": "Синтетика і кольорове",
 "iot_wash_anti_mites": "Проти кліщів", "iot_wash_ariel_clean_cycle": "Ariel: чисте прання", "iot_wash_ariel_cold_cycle": "Ariel: холодне прання",
 "iot_wash_ariel_fresh_cycle": "Ariel: свіжість", "iot_wash_baby_sanitizer": "Дитяче: дезінфекція", "iot_wash_backpacks": "Рюкзаки",
 "iot_wash_bathrobe": "Халати", "iot_wash_bed_linen": "Постільна білизна", "iot_wash_bleaching": "Відбілювання", "iot_wash_blood_stains": "Плями крові",
 "iot_wash_cashmere": "Кашемір", "iot_wash_chocolate_stains": "Плями шоколаду", "iot_wash_cold_wash": "Холодне прання", "iot_wash_colored": "Кольорове",
 "iot_wash_colored_anti_stain": "Кольорове проти плям", "iot_wash_colored_delicate": "Кольорове делікатне", "iot_wash_coloured": "Кольорове (варіант 2)",
 "iot_wash_cotton": "Бавовна (застосунок)", "iot_wash_cuddly_toys": "М'які іграшки", "iot_wash_curtains": "Штори", "iot_wash_dark": "Темне",
 "iot_wash_dash_clean_cycle": "Dash: чисте прання", "iot_wash_dash_cold_cycle": "Dash: холодне прання", "iot_wash_dash_fresh_cycle": "Dash: свіжість",
 "iot_wash_delicate": "Делікатне", "iot_wash_delicate_antiallergy": "Делікатне антиалергія", "iot_wash_delicate_colors": "Делікатне кольорове",
 "iot_wash_delicate_dark": "Делікатне темне", "iot_wash_delicate_tablecloths": "Делікатні скатертини", "iot_wash_delicate_whites": "Делікатне біле",
 "iot_wash_denim_jeans": "Джинси", "iot_wash_diving_suits": "Гідрокостюми", "iot_wash_down_jackets": "Пухові куртки", "iot_wash_fruit_stains": "Плями фруктів",
 "iot_wash_handwash": "Ручне прання", "iot_wash_handwash_colored": "Ручне кольорове", "iot_wash_handwash_dark": "Ручне темне", "iot_wash_lingerie": "Спідня білизна",
 "iot_wash_masks_refresh": "Маски: освіження", "iot_wash_masks_sanification": "Маски: дезінфекція", "iot_wash_mats": "Килимки",
 "iot_wash_men_s_trousers": "Чоловічі штани", "iot_wash_mixed": "Змішане (застосунок)", "iot_wash_new_clothes": "Новий одяг",
 "iot_wash_perfect_white": "Ідеально біле", "iot_wash_pets": "Речі тварин", "iot_wash_pets_hair_removal": "Шерсть тварин",
 "iot_wash_pets_odours_stains_removal": "Запахи і плями тварин", "iot_wash_rapid_14": "Експрес 14 хв", "iot_wash_rapid_30": "Експрес 30 хв",
 "iot_wash_rapid_44": "Експрес 44 хв", "iot_wash_rapid_59": "Експрес 59 хв", "iot_wash_resistant_colored": "Стійке кольорове",
 "iot_wash_resistant_dark": "Стійке темне", "iot_wash_resistant_whites": "Стійке біле", "iot_wash_rinse": "Полоскання (застосунок)",
 "iot_wash_silk": "Шовк", "iot_wash_ski_suit": "Лижний костюм", "iot_wash_spin": "Віджим (застосунок)", "iot_wash_sport": "Спорт (застосунок)",
 "iot_wash_sport_anti_odor": "Спорт проти запаху", "iot_wash_swimsuits_and_bikinis": "Купальники", "iot_wash_synthetic": "Синтетика",
 "iot_wash_tablecloths": "Скатертини", "iot_wash_technical_fabrics": "Технічні тканини", "iot_wash_technical_jackets": "Технічні куртки",
 "iot_wash_tennis_tie_break": "Теніс", "iot_wash_trainers": "Кросівки", "iot_wash_whites": "Біле", "iot_wash_wine_stains": "Плями вина", "iot_wash_wool": "Вовна"}
# Фази програми (prPhase) — як у бібліотеці pyhOn; невідомі показуємо кодом
PHASES = {0: "Готова", 1: "Прання", 2: "Прання", 3: "Віджим", 4: "Полоскання", 5: "Полоскання", 6: "Полоскання", 7: "Сушіння", 8: "Сушіння",
          9: "Пара", 10: "Готова", 11: "Віджим", 12: "Зважування", 13: "Зважування", 14: "Прання", 15: "Прання", 16: "Прання", 17: "Полоскання",
          18: "Полоскання", 19: "Відкладений старт", 20: "Обертання", 24: "Освіження", 25: "Прання", 26: "Нагрів", 27: "Прання"}
