#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""解析官方 19.2 版本更新公告（lol.qq.com/gicp/news/662/37104917.html，GBK）。

结构：<h4>小节</h4> → <ul><li>条目名<ul><li>字段：旧值 &rarr; 新值</li></ul></li></ul>
另有少量「旧 → 新」直接写在 <p> 里。本脚本以「条目行」为单位：
  一条 = 一个含箭头的 li 叶子节点 或 含箭头的 p；
  一条内可能有多组「旧 → 新」（如 xx、yy 分开写），全部保留。
输出 data/patch_19_2_official.json 与 .csv，逐条带公告 id 与来源链接。
"""
import csv
import json
import re
import sys
from html.parser import HTMLParser

SRC = "data/raw/patch_19_2_official.html"
DOCID = "37104917"
URL = f"https://lol.qq.com/gicp/news/662/{DOCID}.html"
OUT_JSON = "data/patch_19_2_official.json"
OUT_CSV = "data/patch_19_2_official.csv"

ARROW = re.compile(r"\s*(?:→|⇒|->|—>|＞)\s*")
NOTE = re.compile(r"[（(]注[：:]([^）)]*)[）)]")


class Parser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.li = []          # 当前打开 li 栈：{"own": [...], "section": str}
        self.p_buf = None     # 正在收集的 p（li 内不收集）
        self.h4 = None
        self.section = ""
        self.sub = ""
        self.h1 = None
        self.title = ""
        self.blocks = []      # 顺序化的条目行

    def handle_starttag(self, tag, attrs):
        if tag == "li":
            self.li.append({"own": [], "section": self.section})
        elif tag == "p":
            self.p_buf = [] if not self.li else None
        elif tag == "h4":
            self.h4 = []
        elif tag in ("h1", "h2"):
            self.h1 = []

    def handle_endtag(self, tag):
        if tag == "li" and self.li:
            frame = self.li.pop()
            own = "".join(frame["own"]).strip()
            if not ARROW.search(own) and own == "弈子":
                self.section, self.sub = "弈子", ""
            elif not ARROW.search(own) and re.fullmatch(r"(?:3星)?[45]费", own):
                self.sub = own
            if ARROW.search(own):
                parent = "".join(self.li[-1]["own"]).strip() if self.li else ""
                sec = frame["section"] + (("·" + self.sub) if self.sub else "")
                self.blocks.append({"kind": "li", "section": sec,
                                    "target": clean_name(parent), "text": own})
        elif tag == "p" and self.p_buf is not None:
            txt = "".join(self.p_buf).strip()
            self.p_buf = None
            if not ARROW.search(txt):
                if txt.strip() == "弈子":
                    self.section, self.sub = "弈子", ""
                elif re.fullmatch(r"(?:3星)?[45]费", txt.strip()):
                    self.sub = txt.strip()
            if ARROW.search(txt):
                self.blocks.append({"kind": "p", "section": self.section + (("·" + self.sub) if self.sub else ""),
                                    "target": clean_name(txt.split("：")[0]),
                                    "text": txt})
        elif tag == "h4" and self.h4 is not None:
            self.section = "".join(self.h4).strip()
            self.sub = ""
            self.h4 = None
        elif tag in ("h1", "h2") and self.h1 is not None:
            t = "".join(self.h1).strip()
            if t and not self.title:
                self.title = t
            self.h1 = None

    def handle_data(self, data):
        if self.h4 is not None:
            self.h4.append(data)
        elif self.h1 is not None:
            self.h1.append(data)
        if self.li:
            self.li[-1]["own"].append(data)
            cur = "".join(self.li[-1]["own"]).strip()
            if cur == "弈子":
                self.section, self.sub = "弈子", ""
            elif re.fullmatch(r"(?:3星)?[45]费", cur):
                self.sub = cur
        elif self.p_buf is not None:
            self.p_buf.append(data)


def clean_name(s):
    s = re.sub(r"\s+", " ", s or "").strip()
    s = s.split("：")[0]
    s = re.sub(r"[【】■]", "", s).strip()
    if " " in s:
        s = s.split(" ")[0]
    return s[:20]


def split_pairs(text):
    note = NOTE.search(text)
    core = NOTE.sub("", text).strip()
    # 先按「字段名：」切开，避免 "a：1 → 2   b：3 → 4" 把 b 粘到 a 的新值上
    segs = re.split(r"(?<=[^\s])\s{2,}(?=[\u4e00-\u9fa5A-Za-z（）()/]{1,24}：)|"
                    r"(?<=[^\s])\s(?=[\u4e00-\u9fa5A-Za-z（）()/]{1,24}：)", core)
    pairs = []
    for seg in segs:
        seg = seg.strip()
        if not ARROW.search(seg):
            continue
        parts = ARROW.split(seg)
        for i in range(len(parts) - 1):
            left, right = parts[i].strip(), parts[i + 1].strip()
            field, _, old = left.rpartition("：")
            if not field:
                field, old = "", left
            pairs.append({"field": field.strip(), "old": old.strip(), "new": right})
    return pairs, (note.group(1).strip() if note else "")


def main():
    raw = open(SRC, "rb").read().decode("gbk")
    p = Parser()
    p.feed(raw)

    items = []
    for b in p.blocks:
        pairs, note = split_pairs(b["text"])
        items.append({
            "id": f"OFF-19.2-{len(items)+1:03d}",
            "section": b["section"],
            "target": b["target"],
            "kind": b["kind"],
            "pairs": pairs,
            "note": note,
            "raw": b["text"],
            "docid": DOCID,
            "url": URL,
        })

    n = len(items)
    if not 100 <= n <= 110:
        print(f"条目行数 {n}，超出 100~110，需复核")
        sys.exit(1)

    meta = {
        "docid": DOCID, "url": URL, "charset": "gbk", "accessed": "2026-12-16",
        "title": p.title,
        "sections": sorted({it["section"] for it in items if it["section"]}),
        "count_items": n,
        "team_claim": 105,
        "diff_vs_claim": n - 105,
        "count_pairs": sum(len(it["pairs"]) for it in items),
        "count_with_number": sum(1 for it in items
                                 if any(re.search(r"\d", x["old"] + x["new"]) for x in it["pairs"])),
        "count_with_note": sum(1 for it in items if it["note"]),
        "items": items,
    }
    json.dump(meta, open(OUT_JSON, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    with open(OUT_CSV, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", "section", "target", "field", "old", "new", "note", "src_docid", "src_url"])
        for it in items:
            for pr in it["pairs"]:
                w.writerow([it["id"], it["section"], it["target"], pr["field"],
                            pr["old"], pr["new"], it["note"], DOCID, URL])

    secs = {}
    for it in items:
        secs[it["section"] or "-"] = secs.get(it["section"] or "-", 0) + 1
    print(f"公告 {DOCID}：{n} 条（字段对 {meta['count_pairs']}，含数字 "
          f"{meta['count_with_number']}，带备注 {meta['count_with_note']}）")
    print("小节：", secs)
    print("标题：", p.title)


if __name__ == "__main__":
    main()
