# -*- coding: utf-8 -*-
"""Т164 (16.11.2026, власник: «входной пакетник … требуется расшифровка ошибок и доработка его функций»; «работает при
завышенном и заниженном напряжении и выдаёт ошибки в это время. Все ошибки должны быть расшифрованы и показаны в работе,
также если данные пакетником отдаются они также должны быть отображены»).

Розшифровка сирих даних автомата на вводі TOMPD-63LW/63SW (Tuya Local, DP за стандартом Tuya для автоматів «dlq») у
шаблонах HA — спільне для сповіщень (mk_automations.py), помічників (mk_template.py) і сторінки (build_dashboard.py).
Звірено з даними 16.11 16:23–17:18 (сім вимкнень захистом): код 2048 — коли напруга була 134…192 В, 1024 — 251,9 В."""

# DP 9 «fault» — бітова маска, 17 ознак (стандарт Tuya dlq; у профілі cloudcutter цього автомата — bitmap maxlen 17)
FAULT_NAMES = ["коротке замикання", "імпульсна перенапруга", "перевантаження", "витік струму", "перегрів",
               "пожежна тривога", "завелика потужність", "самоперевірка ПЗВ", "надструм", "перекіс фаз",
               "підвищена напруга", "знижена напруга", "обрив фази", "зникнення живлення", "магнітне втручання",
               "борг передоплати", "баланс вичерпано"]


def fault(code_expr, var="f_"):
    """Jinja: {% set <var> = 'знижена напруга' %} — назви ввімкнених ознак через кому; '' — несправності немає."""
    names = "[" + ",".join("'%s'" % n for n in FAULT_NAMES) + "]"
    return ("{% set c_ = (" + code_expr + ") | int(0) %}{% set n_ = " + names + " %}{% set fs_ = namespace(t=[]) %}"
            "{% for i_ in range(17) %}{% if (c_ // (2 ** i_)) % 2 == 1 %}{% set fs_.t = fs_.t + [n_[i_]] %}{% endif %}{% endfor %}"
            "{% if c_ >= 131072 %}{% set fs_.t = fs_.t + ['невідомий код ' ~ c_] %}{% endif %}"
            "{% set " + var + " = fs_.t | join(', ') %}")


def phase(raw_expr):
    """Jinja: із сирого DP 6 «phase_a» (base64, 8 байт: напруга ×0,1 В — 2 байти, струм мА — 3, потужність Вт — 3) —
    v_ (В), a_ (А), w_ (Вт); ok_ — чи є що розібрати."""
    return ("{% set r_ = " + raw_expr + " %}{% set ok_ = r_ is string and r_ | length >= 12 %}"
            "{% set v_ = none %}{% set a_ = none %}{% set w_ = none %}"
            "{% if ok_ %}{% set b_ = r_ | base64_decode(None) %}{% if b_ | length >= 8 %}"
            "{% set v_ = (b_[0] * 256 + b_[1]) / 10 %}{% set a_ = (b_[2] * 65536 + b_[3] * 256 + b_[4]) / 1000 %}"
            "{% set w_ = b_[5] * 65536 + b_[6] * 256 + b_[7] %}{% else %}{% set ok_ = false %}{% endif %}{% endif %}")


def limits(raw2_expr, raw1_expr):
    """Jinja: пороги захисту. DP 18 «alarm_set_2» — групи по 4 байти [тип, увімкнено, значення (2 байти)]: 1 — струм, А;
    3 — підвищена напруга, В; 4 — знижена, В. DP 17 «alarm_set_1»: тип 4 — струм витоку, мА.
    → lim_.i, lim_.hi, lim_.lo, lim_.leak (none — немає або вимкнено)."""
    return ("{% set lim_ = namespace(i=none, hi=none, lo=none, leak=none) %}"
            "{% set s2_ = " + raw2_expr + " %}{% if s2_ is string and s2_ | length >= 8 %}{% set q_ = s2_ | base64_decode(None) %}"
            "{% for k_ in range(0, (q_ | length) - 3, 4) %}{% set x_ = q_[k_ + 2] * 256 + q_[k_ + 3] %}{% if q_[k_ + 1] %}"
            "{% if q_[k_] == 1 %}{% set lim_.i = x_ %}{% elif q_[k_] == 3 %}{% set lim_.hi = x_ %}{% elif q_[k_] == 4 %}"
            "{% set lim_.lo = x_ %}{% endif %}{% endif %}{% endfor %}{% endif %}"
            "{% set s1_ = " + raw1_expr + " %}{% if s1_ is string and s1_ | length >= 8 %}{% set q1_ = s1_ | base64_decode(None) %}"
            "{% for k_ in range(0, (q1_ | length) - 3, 4) %}{% if q1_[k_] == 4 and q1_[k_ + 1] %}"
            "{% set lim_.leak = q1_[k_ + 2] * 256 + q1_[k_ + 3] %}{% endif %}{% endfor %}{% endif %}")


def limits_fallback(store_expr):
    """Jinja (після limits()): чого автомат зараз не передав — із запам'ятованого рядка «низ|верх|струм|витік»
    (input_text.breaker_limits; пороги автомат шле не завжди: після перепідключення 16.11 16:35 їх у даних не було)."""
    return ("{% set p_ = ((" + store_expr + ") | string).split('|') %}{% if p_ | length == 4 %}"
            "{% if lim_.lo is none and p_[0] | int(-1) >= 0 %}{% set lim_.lo = p_[0] | int %}{% endif %}"
            "{% if lim_.hi is none and p_[1] | int(-1) >= 0 %}{% set lim_.hi = p_[1] | int %}{% endif %}"
            "{% if lim_.i is none and p_[2] | int(-1) >= 0 %}{% set lim_.i = p_[2] | int %}{% endif %}"
            "{% if lim_.leak is none and p_[3] | int(-1) >= 0 %}{% set lim_.leak = p_[3] | int %}{% endif %}{% endif %}")


def limits_all(st):
    """Пороги: зі стану st (наприклад, trigger.to_state або states.switch.breaker), а чого немає — із запам'ятованих."""
    return (limits(st + ".attributes.get('alarm_set_2') if " + st + " is not none else none",
                   st + ".attributes.get('alarm_set_1') if " + st + " is not none else none")
            + limits_fallback("states('input_text.breaker_limits')"))


# числа з комою
V1 = "{{ ('%.1f' % v_) | replace('.', ',') }}"                      # 224,7
A2 = "{{ ('%.2f' % a_) | replace('.', ',') }}"                      # 12,65
KW2 = "{{ ('%.2f' % (w_ / 1000)) | replace('.', ',') }}"            # 2,83
LIMITS_TXT = ("{{ ([('напруга ' ~ lim_.lo ~ '–' ~ lim_.hi ~ ' В') if (lim_.lo is not none and lim_.hi is not none) else none,"
              " ('струм до ' ~ lim_.i ~ ' А') if lim_.i is not none else none,"
              " ('витік ' ~ lim_.leak ~ ' мА') if lim_.leak is not none else none] | reject('none') | join(', ')) or 'не передано' }}")
