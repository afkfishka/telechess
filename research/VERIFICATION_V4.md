# Воспроизводимая проверка целостности исследования v4

Запуск: python research/verify_v4.py. Скрипт только читает сохранённые synthetic RAW и исходные
замороженные файлы, не использует сети/телефона/LLM и не меняет gold, rubric или schema.

- Frozen original hundred SHA256: b5cc331c9030b9ba60dfd56353c58f393e80603a067f1726a2048a6f55e68cf6 — OK.
- Rubric SHA256: 33ca8028109fee07be960123c9437c493d7b3b9f14b78354aaeafd269d40f8b7 — OK; schema ровно 5 полей.
- Основные 100, red-team 114 (100+14), long-overlay 112 (100+12) — первые сто полностью совпадают.
- Фиксированная телефонная выборка: ровно 60 уникальных ID, модельный вход не содержит gold.
- Проверено RAW наборов: 23, Android Qwen3.5 4B 19 попыток и 4 HTTP ошибки сохранены.
- Для каждого набора исходный summarise повторно вычислил exact, event precision/recall/F1,
  наличие правильных ID/автора, false Brilliant/Blunder и evidence, совпадение подтверждено.

| RAW-файл | n | Exact | Event F1 | False Brilliant / Blunder |
| --- | ---: | ---: | ---: | ---: |
| gemma4_holdout_v4_60.json | 60 | 19/60 | 0.8378 | 0 / 0 |
| qwen35_2b_holdout_v4_60.json | 60 | 7/60 | 0.7312 | 8 / 0 |
| qwen35_4b_holdout_v4_60.json | 19 | 1/19 | 0.5333 | 3 / 0 |
| ministral3_3b_holdout_v4_60.json | 20 | 8/20 | 0.6667 | 1 / 0 |
| qwen3_2507_holdout_v4_60.json | 10 | 1/10 | 0.7692 | 0 / 0 |
| pc_gemma4_e2b_gpu_v4.json | 100 | 29/100 | 0.8062 | 0 / 3 |
| pc_lfm3_17b_gpu_v4.json | 100 | 7/100 | 0.7190 | 86 / 5 |
| pc_ministral3_3b_gpu_v4.json | 100 | 36/100 | 0.6327 | 1 / 0 |
| pc_qwen35_2b_gpu_v4.json | 100 | 7/100 | 0.7226 | 7 / 0 |
| pc_qwen35_4b_gpu_v4.json | 100 | 26/100 | 0.8333 | 10 / 0 |
| pc_qwen35_4b_q3_gpu_v4.json | 100 | 21/100 | 0.7455 | 16 / 1 |
| pc_qwen35_4b_q5_gpu_v4.json | 100 | 27/100 | 0.8130 | 11 / 0 |
| pc_qwen3_instruct2507_gpu_v4.json | 100 | 16/100 | 0.7794 | 1 / 1 |
| pc_gemma4_e2b_redteam_v4.json | 14 | 2/14 | 0.4286 | 6 / 1 |
| pc_ministral3_3b_redteam_v4.json | 14 | 3/14 | 0.6667 | 1 / 0 |
| pc_qwen35_2b_redteam_v4.json | 14 | 0/14 | 0.4444 | 9 / 0 |
| pc_qwen35_4b_redteam_v4.json | 14 | 4/14 | 0.5455 | 4 / 0 |
| pc_qwen3_instruct2507_redteam_v4.json | 14 | 3/14 | 0.5000 | 2 / 1 |
| pc_qwen35_4b_stress_2048_v4.json | 12 | 2/12 | 0.8421 | 3 / 0 |
| pc_qwen35_4b_stress_4096_v4.json | 12 | 5/12 | 0.8571 | 4 / 0 |
| pc_qwen35_4b_stress_8192_v4.json | 12 | 6/12 | 0.8571 | 2 / 0 |
| pc_qwen3_instruct2507_stress_2048_v4.json | 12 | 1/12 | 0.8889 | 0 / 0 |
| pc_qwen3_instruct2507_stress_4096_v4.json | 12 | 2/12 | 0.8889 | 0 / 0 |

**Ограничения:** это структурная целостность и воспроизведение автоматического
scorer, а не независимая человеческая разметка и не доказательство причинно
верного объяснения. Запросы для Qwen4B 19/60, Ministral 20/60 и Qwen3 2507
10/60 остаются **неполными**. Никакой новый HTTP inference не запускался.
