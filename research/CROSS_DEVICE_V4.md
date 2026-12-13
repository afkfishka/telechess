# Согласованность A55 CPU и Windows RTX 2060 CUDA

Только сохранённые синтетические v4 ответы; никакого нового инференса. Сопоставляются строго одинаковые ID, рубрика, Q4 GGUF, контекст2048 и max192. Частично пройденные серии **не** равнозначны полной выборке.

| Модель | n пар (из 60) | Одинаковая категория | Разные автор/target | A55 HTTP mean / RTX HTTP mean | Примеры расхождений |
| --- | ---: | ---: | ---: | ---: | --- |
| Qwen3.5 2B Q4 | 60 | 51/60 | 1/60 | 20.1 с / 0.91 с | v4-forward-secret: brilliant vs best; v4-typing: book vs best |
| Qwen3.5 4B Q4 | 15 | 13/15 | 0/15 | 80.8 с / 3.64 с | v4-groceries: book vs good; v4-lost-key: brilliant vs best |
| Qwen3 2507 Q4 | 10 | 9/10 | 0/10 | 61.5 с / 2.10 с | v4-unresolved-choice: good vs excellent |
| Gemma 4 E2B Q4 | 60 | 57/60 | 1/60 | 19.0 с / 1.38 с | v4-unanswered-detail: best vs good; v4-empathetic-choice: book vs excellent |
| Ministral 3B Q4 | 20 | 18/20 | 0/20 | 43.8 с / 1.40 с | v4-cooperate: brilliant vs best; v4-late-note: none vs best |

Одинаковая категория не гарантирует её правильность. Устройства могут различаться по округлению/модельной реализации даже при temperature=0. HTTP mean включает первое обращение, не заменяет throughput llama-bench. Отсутствующие A55 ID не включены, метрики для n<60 нельзя ранжировать на равных с 60/60.
