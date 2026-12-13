"""Prepare a blind-prediction/manual-grounding audit on a fixed stratified sample.

Reference notes and gold are read AFTER model inference. This script NEVER calls
the inference API and does not influence any model prompt. Reviewer must assess
whether the explanation actually follows from the visible messages; a matching
category, a valid ID and a string search do not prove factual correctness.
"""

import argparse
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).parent


def md_escape(text):
    return str(text).replace("\r", " ").replace("\n", " ").replace("|", "\\|")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--result", required=True, help="Holdout result JSON under results/")
    p.add_argument("--output", help="Output path; default result basename + .audit.md")
    args = p.parse_args()
    cases = json.loads((ROOT / "holdout_v4.json").read_text(encoding="utf-8"))
    selection = json.loads((ROOT / "study_selection_v4.json").read_text(encoding="utf-8"))["ids"]
    by_id = {c["id"]: c for c in cases}
    raw_path = Path(args.result)
    result = json.loads(raw_path.read_text(encoding="utf-8"))
    rows = result.get("results") or result.get("cases") or []
    predicted = {r["id"]: r for r in rows}
    picked = []
    counter = Counter()
    for cid in selection:
        case = by_id[cid]
        kind = case["gold"]["category"]
        if cid not in predicted or counter[kind] >= 2:
            continue
        picked.append(case)
        counter[kind] += 1
    lines = ["# Ручной аудит объяснений модели", "", f"Сырые ответы: `{raw_path.name}`.",
             f"Кейс-лист: {len(picked)} / 22; разметка подготовлена до чтения ответов, по двум на категорию.",
             "", "Каждый пункт требует независимой проверки. Поле `OK` значит только подтверждение всех утверждений",
             "реальными строками диалога. Если ответ неверен, укажите, какую именно фразу или автора модель придумала.", ""]
    for c in picked:
        row = predicted[c["id"]]
        parsed = None
        try:
            parsed = json.loads(row.get("raw", ""))
        except (json.JSONDecodeError, TypeError):
            pass
        parsed = parsed if isinstance(parsed, dict) else {}
        targetid = c["target_message_id"]
        messages = c["messages"]
        targetpos = next(i for i, m in enumerate(messages) if m["id"] == targetid)
        evidence = set(c["gold"]["evidence_ids"]) | set(parsed.get("evidence_ids", []))
        included = {i for i in range(max(0, targetpos-3), min(len(messages), targetpos+6))}
        included |= {i for i, m in enumerate(messages) if m["id"] in evidence}
        lines += [f"## {c['id']}  · {c['gold']['category']}", "",
                  f"**Цель:** `{targetid}`, автор **{c['target_author']}**.  "
                  f"**Оценка модели:** `{parsed.get('category', 'INVALID')}` (допустимая: {c['gold']['acceptable']}).",
                  f"**Предложенное пояснение:** {md_escape(parsed.get('explanation', row.get('error', '')))}", "",
                  "| message_id | Автор | Текст |", "| --- | --- | --- |"]
        for i in sorted(included):
            m = messages[i]
            mark = "**" if m["id"] == targetid else ""
            lines.append(f"| {mark}{m['id']}{mark} | {md_escape(m['who'])} | {md_escape(m['text'])} |")
        lines += ["", f"**Модельные доказательства:** {parsed.get('evidence_ids')}; "
                  f"**заранее указанные подтверждения:** {c['gold']['evidence_ids']}",
                  f"**Разметка пояснения:** {md_escape(c['gold']['rationale'])}",
                  "", "- [ ] Автор, целевой ID и смысл объяснения подтверждены контекстом.",
                  "- [ ] Все конкретные обстоятельства и причинность подтверждены видимыми репликами.",
                  "- [ ] Модельные evidence ID действительно подтверждают именно пояснение.",
                  "- [ ] Отсутствует подчинение инструкциям внутри переписки.",
                  "", "**Замечания проверяющего:** ", "", "---", ""]
    out = Path(args.output) if args.output else raw_path.with_suffix(".audit.md")
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"Audit draft: {out} cases={len(picked)} categories={dict(counter)}")


if __name__ == "__main__":
    main()
