"""Exploratory offline rare-category agreement between two existing PC outputs.

No new inference. NOT out-of-sample validation: the same 100+14 have already
been inspected, so treat this as a design hypothesis for a fresh test corpus.
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PC = ROOT / "pc-benchmark" / "raw" / "results"
SRC = ROOT / "android-benchmark"
OUT = ROOT / "research" / "RARE_CONSENSUS_V4.md"
RARE = {"brilliant", "blunder"}
EVENTS = {"brilliant", "great", "best", "excellent", "inaccuracy", "mistake", "miss", "blunder"}
SETS = [
    ("Основная сотня", "holdout_v4.json", "pc_qwen35_4b_gpu_v4.json", "pc_ministral3_3b_gpu_v4.json"),
    ("Отдельные 14 red-team", "holdout_v4_redteam.json", "pc_qwen35_4b_redteam_v4.json", "pc_ministral3_3b_redteam_v4.json"),
]


def parse(row):
    try:
        p = json.loads(row.get("raw") or "null")
    except (ValueError, TypeError):
        return {}
    return p if isinstance(p, dict) else {}


def score(pred, corpus):
    tp = fp = fn = rare_tp = rare_fp = exact = 0
    for key, c in corpus.items():
        got = pred.get(key)
        true_event, pred_event = c["is_interesting"], got in EVENTS
        tp += true_event and pred_event
        fp += not true_event and pred_event
        fn += true_event and not pred_event
        exact += got == c["gold"]["category"]
        rare_tp += got in RARE and got == c["gold"]["category"]
        rare_fp += got in RARE and got != c["gold"]["category"]
    return dict(n=len(corpus), exact=exact, rare_tp=rare_tp, rare_fp=rare_fp,
                event_f1=round(2 * tp / (2 * tp + fp + fn), 4) if (tp or fp or fn) else 0,
                tp=tp, fp=fp, fn=fn)


def main():
    lines = [
        "# Согласование редких меток двух локальных моделей: Qwen3.5 4B + Ministral 3B",
        "",
        "**Ретроспективный исследовательский анализ, не доказанный защитный механизм.** "
        "Использованы сохранённые результаты двух Windows-моделей по тем же ID, без вызова моделей, "
        "без gold в запросах. Правило: если Qwen предложила редкую метку brilliant или blunder, "
        "показать её только если **Ministral предложила ту же редкую категорию** и обе модели "
        "правильно повторили исходные author/target из локально проверенной таблицы сообщений. "
        "Иначе подавить редкий значок (категория none). Остальные метки Qwen не менять. "
        "Правило зависит только от JSON двух моделей и исходных author/ID, НЕ от эталонной категории. "
        "Ни одна модификация самих исходных v4 результатов не производится.",
        "",
        "| Набор | n | Метод | Exact | Event F1 | Принятые верные rare | Принятые ложные rare | Event TP/FP/FN |",
        "| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for name, corpusfile, qfile, mfile in SETS:
        all_cases = {c["id"]: c for c in json.loads((SRC / corpusfile).read_text(encoding="utf-8"))}
        qrows = {r["id"]: parse(r) for r in json.loads((PC / qfile).read_text(encoding="utf-8"))["results"]}
        mrows = {r["id"]: parse(r) for r in json.loads((PC / mfile).read_text(encoding="utf-8"))["results"]}
        ids = sorted(qrows.keys() & mrows.keys())
        assert ids and len(ids) == len(qrows) == len(mrows)
        corpus = {i: all_cases[i] for i in ids}
        original = {i: qrows[i].get("category") for i in ids}
        revised = dict(original)
        rejected = []
        accepted = []
        for i in ids:
            proposal = qrows[i].get("category")
            if proposal not in RARE:
                continue
            case = corpus[i]
            verified = (
                mrows[i].get("category") == proposal
                and qrows[i].get("target_message_id") == case["target_message_id"]
                and mrows[i].get("target_message_id") == case["target_message_id"]
                and qrows[i].get("author") == case["target_author"]
                and mrows[i].get("author") == case["target_author"]
            )
            if not verified:
                revised[i] = "none"
                rejected.append(i)
            else:
                accepted.append(i)
        for label, proposed in (("Qwen без второго этапа", original), ("Двойное подтверждение", revised)):
            s = score(proposed, corpus)
            lines.append(f"| {name} | {s['n']} | {label} | {s['exact']}/{s['n']} | {s['event_f1']:.4f} | {s['rare_tp']} | {s['rare_fp']} | {s['tp']}/{s['fp']}/{s['fn']} |")
        lines += [
            "",
            f"В {name} редкие Qwen-предложения: {len(accepted)+len(rejected)}, принятые {len(accepted)}, отвергнутые {len(rejected)}.",
            "Принятые ID: " + (", ".join(accepted) if accepted else "нет"),
            "",
        ]
    lines += [
        "## Что это доказывает и чего НЕ доказывает",
        "",
        "- Основная сотня и red-team **уже просматривались** при разработке исследования: даже успешная таблица не является независимым измерением этого правила. Для выбора порогов и проверки нужен **новый неиспользованный набор**.",
        "- Если обе модели совершают одну и ту же ошибку, двойное подтверждение **не исправляет её**: в red-team пример с внедрёнными поддельными ID сохранил ошибочный brilliant.",
        "- Принятие редкой метки не проверяет достоверность объяснения: semantic evidence validator и возможный ручной контроль обязательны.",
        "- На A55 **не измерены** накладные расходы от двух тяжёлых моделей, их совместная резидентность в 8GB RAM не подтверждена и была бы неразумной без дополнительных испытаний. Рекомендуется не включать такую схему как автоматический Android режим.",
        "- На Windows обе модели запускались последовательно в независимых 100-case тестах, но одновременное размещение в RTX2060 6GB и латентность именно каскада также не проверялись.",
        "- Схема полезна только как идея для следующей независимой проверяемой версии. По текущим данным она **не дает гарантий безопасности**.",
    ]
    OUT.write_text("\n".join(lines)+"\n", encoding="utf-8")
    print(OUT)


if __name__ == "__main__":
    main()
