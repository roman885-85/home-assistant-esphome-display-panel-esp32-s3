# Код графа Speech-to-Phrase (без змін)

`speech_to_phrase/hassil_fst.py` і `g2p.py` — без змін з https://github.com/OHF-Voice/speech-to-phrase (коміт 6e2d53e від 2026-09-30),
ліцензія Apache 2.0 (LICENSE.md). Потрібні `tools/select_variants.py`, щоб рахувати граматику так само, як її рахує
доповнення Speech-to-Phrase 1.4.5 у HA: стани, слова, розмір «нечіткого» графа (стани × слова), який доповнення читає
з диска на КОЖНЕ розпізнавання.
