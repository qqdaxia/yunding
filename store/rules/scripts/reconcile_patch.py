#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""官方 vs 第三方 19.2 改动对账。

第三方 = 规则库 v1 的 6 条精选数值改动 + 1 条口径项（原表来源 S06 op.gg 镜像）。
官方  = data/patch_19_2_official.json（公告 37104917）。
规则：数字一致 → matched；数字不同 → conflict（两者并列，不合并）；
      官方没有 → third_party_only，状态 unconfirmed。
"""
import json
import re

OFF = "data/patch_19_2_official.json"
OUT = "data/patch_19_2_reconcile.json"

THIRD_PARTY = [
    {"topic": "艾希", "field": "命中效果系数", "old": "60%", "new": "45%",
     "claim": "削弱", "match_by": ("艾希",)},
    {"topic": "阿萝拉", "field": "技能最大跳跃距离", "old": "10格", "new": "4格",
     "claim": "削弱", "match_by": ("阿萝拉",)},
    {"topic": "阿卡丽", "field": "技能易伤", "old": "10%", "new": "8%",
     "claim": "削弱", "match_by": ("阿卡丽",)},
    {"topic": "贝蕾亚", "field": "强化普攻", "old": "80/120/190", "new": "83/125/210",
     "claim": "加强", "match_by": ("贝蕾亚",)},
    {"topic": "纳什之牙", "field": "攻击速度", "old": "10%", "new": "15%",
     "claim": "加强", "match_by": ("纳什之牙",)},
    {"topic": "适应性头盔", "field": "双抗", "old": "30", "new": "35",
     "claim": "加强（光明版 80→85）", "match_by": ("适应性头盔",)},
    {"topic": "强化符文梯度数据", "field": "sourceVersion", "old": "19.1c", "new": "",
     "claim": "非官方；版本口径过期", "match_by": ()},
]


def nums(s):
    """只比数字串，忽略「物理加成/格/秒」这类后缀。"""
    return tuple(re.findall(r"\d+(?:\.\d+)?", s or ""))


def main():
    off = json.load(open(OFF, encoding="utf-8"))
    items = off["items"]
    rows = []
    for tp in THIRD_PARTY:
        hit = None
        if tp["match_by"]:
            cands = [it for it in items if tp["match_by"][0] in (it["target"] + it["raw"])]
            for it in cands:
                for pr in it["pairs"]:
                    if nums(pr["old"]) == nums(tp["old"]) and nums(pr["new"])[:len(nums(tp["new"]))] == nums(tp["new"]):
                        hit = (it, pr)
                        break
                if hit:
                    break
            if hit is None and cands:
                # 数字不一致 → 冲突，取第一条作为并列对象
                hit = (cands[0], cands[0]["pairs"][0])
                verdict = "conflict"
            else:
                verdict = "matched" if hit else "third_party_only"
        else:
            verdict = "third_party_only"

        row = {
            "topic": tp["topic"], "field_tp": tp["field"],
            "old_tp": tp["old"], "new_tp": tp["new"], "claim_tp": tp["claim"],
            "verdict": verdict,
            "official_id": hit[0]["id"] if hit else "",
            "official_section": hit[0]["section"] if hit else "",
            "official_target": hit[0]["target"] if hit else "",
            "field_off": hit[1]["field"] if hit else "",
            "old_off": hit[1]["old"] if hit else "",
            "new_off": hit[1]["new"] if hit else "",
            "official_url": off["url"],
        }
        if verdict == "third_party_only":
            row["status"] = "unconfirmed"
            row["reason"] = "官方公告未列此项；保留第三方口径并标 unconfirmed"
        elif verdict == "conflict":
            row["status"] = "conflict"
            row["reason"] = "两边数字不同，并列保留，不合并"
        else:
            row["status"] = "confirmed"
            row["reason"] = "官方公告同值同向，第三方条目被官方替换"
            if row["field_off"] and row["field_off"] != tp["field"]:
                row["note"] = f"字段名不同：第三方写「{tp['field']}」，官方写「{row['field_off']}」；数值一致"
        rows.append(row)

    summary = {
        "official": {
            "docid": off["docid"], "url": off["url"], "count_items": off["count_items"],
            "count_pairs": off["count_pairs"], "count_with_number": off["count_with_number"],
            "count_with_note": off["count_with_note"], "accessed": off["accessed"],
            "team_claim": 105,
            "diff_vs_claim": off["count_items"] - 105,
        },
        "third_party": {"count_curated": len(rows), "claim_items": 111,
                        "source": "S06 op.gg 版本公告镜像"},
        "verdicts": {
            "matched": sum(1 for r in rows if r["verdict"] == "matched"),
            "conflict": sum(1 for r in rows if r["verdict"] == "conflict"),
            "third_party_only": sum(1 for r in rows if r["verdict"] == "third_party_only"),
        },
        "rows": rows,
    }
    json.dump(summary, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps({"official": summary["official"], "verdicts": summary["verdicts"]},
                     ensure_ascii=False, indent=1))
    for r in rows:
        print(f"- {r['topic']}: {r['verdict']} 官方={r['official_id']} "
              f"({r['old_off']}→{r['new_off']}) 第三方=({r['old_tp']}→{r['new_tp']})")
    return summary


if __name__ == "__main__":
    main()
