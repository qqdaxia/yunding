#!/usr/bin/env python3
"""model_v2：board 级（玩家-局）名次 / 前四原型模型，时间外验证。

设计约束（与本项目既有口径对齐）
- 一行 = 一个玩家在某一局终局棋盘。标签为 placement（1..8）与 top4 = placement<=4。
- 特征只来自 store/snapshots/dt=2026-12-17 与 store/dim_v2；不读 eval/、reports/、store/dim。
- 时间外切分：前一 patch（< 2026-12-16 05:00 CST）训练，后一 patch 测试（标签由 patch 日历解析）。
- 聚类：所有置信区间按局（match_id）做整群自助法，不按行重采样。
- 已知终局泄漏字段 last_round 不进主模型（与名次相关 -0.90，等价于 lore 结果的另一种写法），
  只作为 post-hoc 泄漏探针单独写 leak_probe_posthoc.json，不进入 metrics.json/tables.md。
- M1/M2 的特征全部为终局态（post-hoc retrodiction），predictive_use=prohibited（D52/LK-01）。
- 不可识别：无站位、无逐回合、无强化（augments 全空）、无单位血量/伤害/击杀、无装备槽位号。

用法：
    python3 src/model_v2.py                  # 默认输出 state/model_v2/
    python3 src/model_v2.py --boot 0         # 跳过整群自助法（快速冒烟）
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
import time

import duckdb
import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import patch_util  # noqa: E402

# ---------------------------------------------------------------- 常量与口径

SNAPSHOT = "store/snapshots/dt=2026-12-17"
DIM_V2 = "store/dim_v2"

# 19.2 上线 2026-12-16 05:00 CST = 2026-12-15 21:00 UTC
PATCH_19_2_MS = 1797368400000
PATCH_LABELS = tuple(
    (r.get('patch_id') or '').split(':')[-1]
    for r in patch_util.patch_rows() if r.get('patch_id'))
TRAIN_PATCH = PATCH_LABELS[0] if PATCH_LABELS else ''
TEST_PATCH = PATCH_LABELS[1] if len(PATCH_LABELS) > 1 else (
    PATCH_LABELS[-1] if PATCH_LABELS else '')

# 主模型特征。全部为「终局棋盘」可观测量，语义见报告 §3。
FEATURES = [
    "level",             # 终局等级
    "gold_left",         # 终局剩余金币（不是总收入）
    "units_n",           # 终局场上单位数（人口）
    "total_cost",        # 棋盘单位费用和（维表 cost，当期口径）
    "max_cost",          # 最高单位费用
    "mean_cost",         # 单位平均费用
    "n5", "n4", "n3",    # 5/4/3 费单位个数
    "n_3star", "n_2star",# 三星 / 二星单位个数
    "star_sum",          # 星级和（1..3 逐单位求和）
    "cost_star",         # 费用 × 星级 求和（「星等质量」）
    "item_slots",        # 装备槽位数（同件重复计多槽，见语义审计）
    "items_per_unit",    # 槽位 / 单位数
    "n_units_3items",    # 满装单位数
    "n_units_0items",    # 无装单位数
    "n_active_traits",   # 激活羁绊数（style>=1）
    "max_trait_style",   # 最高羁绊档位（0..4）
    "n_traits_ge3",      # 金档及以上羁绊数
    "n_traits_style4",   # 棱彩羁绊数
    "trait_units_sum",   # 激活羁绊的 num_units 之和
    "max_trait_units",   # 单羁绊最大 num_units
    "n_unique_traits",   # 唯一羁绊数
]

# 构成不变（match 内百分位）扩展特征，只用于 M2。
PCT_FEATURES = [
    "total_cost", "level", "star_sum", "item_slots",
    "trait_units_sum", "n5", "n_3star",
]
PCT_SUFFIX = "_pct"

# 特征语义与来源（写进 metrics.json，供报告 §3 逐项核对）
FEATURE_DOC = {
    "level": ("participants.level", "终局等级；与名次相关 -0.54，含存活时间效应"),
    "gold_left": ("participants.gold_left", "终局剩余金币（约等于未花出，非总收入）；相关 -0.005"),
    "units_n": ("participants.units_n", "终局场上单位数（人口）；相关 -0.46"),
    "total_cost": ("units.character_id ⋈ dim_tft_unit.cost", "棋盘单位费用和；改名后走 dim_tft_lineup_unit_alias"),
    "max_cost": ("同上", "最高单位费用（是否有 5 费大哥）"),
    "mean_cost": ("同上 / units_rows", "平均单位费用"),
    "n5": ("同上", "5 费单位个数"),
    "n4": ("同上", "4 费单位个数"),
    "n3": ("同上", "3 费单位个数"),
    "n_3star": ("units.tier>=3", "三星单位个数"),
    "n_2star": ("units.tier==2", "二星单位个数"),
    "star_sum": ("Σ units.tier", "星级和，等级质量主载体（重要性第一）"),
    "cost_star": ("Σ cost×tier", "费用×星级，星等质量"),
    "item_slots": ("units.items 的 | 分隔槽位计数", "装备槽位数；同名装备重复计槽（语义审计 §4），不是装备件数去重"),
    "items_per_unit": ("item_slots / units_rows", "单位平均装备槽"),
    "n_units_3items": ("槽位>=3 的单位数", "满装单位数"),
    "n_units_0items": ("槽位==0 的单位数", "裸装单位数"),
    "n_active_traits": ("traits.style>=1", "激活羁绊数（含唯一羁绊）"),
    "max_trait_style": ("max traits.style（5 并入 4）", "最高羁绊档位"),
    "n_traits_ge3": ("style>=3 的条数", "金档及以上羁绊数"),
    "n_traits_style4": ("style==4 的条数", "棱彩羁绊数"),
    "trait_units_sum": ("Σ traits.num_units where active", "激活羁绊人数和（KDA 类可变规模羁绊会推高）"),
    "max_trait_units": ("max traits.num_units where active", "单羁绊最大人数"),
    "n_unique_traits": ("trait 名含 UniqueTrait 且 active", "唯一羁绊数"),
}

SEED = 20261220
NEG_SEEDS = 5


# ---------------------------------------------------------------- 数据构建

def _read(con, path):
    return con.execute(f"SELECT * FROM read_csv_auto('{path}')").df()


def build_board(root: str) -> tuple[pd.DataFrame, dict]:
    """返回 (board 表, 构建审计)。一行 = 玩家-局。"""
    con = duckdb.connect()
    os.chdir(root)

    matches = _read(con, f"{SNAPSHOT}/matches.csv")
    parts = _read(con, f"{SNAPSHOT}/participants.csv")
    units = _read(con, f"{SNAPSHOT}/units.csv")
    traits = _read(con, f"{SNAPSHOT}/traits.csv")

    dim_unit = _read(con, f"{DIM_V2}/dim_tft_unit.csv")
    alias = _read(con, f"{DIM_V2}/dim_tft_lineup_unit_alias.csv")
    con.close()

    matches["patch"] = np.where(matches["game_datetime"] >= PATCH_19_2_MS,
                                TEST_PATCH, TRAIN_PATCH)

    # ---- 单位费用（D47）：dim 精确 → 官方别名 → raw rarity → none
    # 禁止 fillna(0)：未解析保持 NULL，来源写入 cost_source，未解析数随费用聚合同列报出。
    cost_by_name = dict(zip(dim_unit["name_en"], dim_unit["cost"]))
    unitkey_cost = dict(zip(dim_unit["unit_key"], dim_unit["cost"]))
    alias_cost = {r: unitkey_cost.get(k) for r, k in
                  zip(alias["raw_api_name"], alias["unit_key"])}

    units["cost"] = units["character_id"].map(cost_by_name)
    units["cost_source"] = np.where(units["cost"].notna(), "dim_exact", None)
    units["cost_ref"] = np.where(units["cost"].notna(),
                                 "dim_tft_unit:" + units["character_id"].astype(str), None)

    miss = units["cost"].isna()
    units.loc[miss, "cost"] = units.loc[miss, "character_id"].map(alias_cost)
    hit_alias = miss & units["cost"].notna()
    units.loc[hit_alias, "cost_source"] = "alias"
    units.loc[hit_alias, "cost_ref"] = (
        "dim_tft_lineup_unit_alias:" + units.loc[hit_alias, "character_id"].astype(str))

    # rarity → cost 仅 rarity 0..3 可判（1/2/3/4 费）；rarity=4 同时覆盖 5 费与 7 费特殊单位，
    # 不可推断（docs/data_model_v2.md §10）。当前 units.csv 无 rarity 列，该支路 0 行。
    if "rarity" in units.columns:
        rar = pd.to_numeric(units["rarity"], errors="coerce")
        rarity_cost = {0: 1, 1: 2, 2: 3, 3: 4}
        miss = units["cost"].isna()
        units.loc[miss, "cost"] = rar[miss].map(rarity_cost)
        hit_rar = miss & units["cost"].notna()
        units.loc[hit_rar, "cost_source"] = "rarity"
        units.loc[hit_rar, "cost_ref"] = (
            "rarity:" + rar[hit_rar].astype(int).astype(str))

    units["cost_source"] = units["cost_source"].fillna("none")
    cost_src_counts = {s: int((units["cost_source"] == s).sum())
                       for s in ("dim_exact", "alias", "rarity", "none")}
    direct_hit = cost_src_counts["dim_exact"]
    alias_hit = cost_src_counts["alias"]
    miss2 = units["cost"].isna()
    unresolved = cost_src_counts["none"]
    # 与 ddl_v2.sql 的 CHECK 对齐：none ⟺ cost IS NULL；枚举值不越界
    units["cost_unresolved"] = (units["cost_source"] == "none").astype(np.int32)
    source_ok = units["cost_source"].isin(["dim_exact", "alias", "rarity", "none"])
    invariant_bad = int(((units["cost"].isna()) != (units["cost_source"] == "none")).sum()
                        + (~source_ok).sum())

    # ---- 逐单位派生量
    it = units["items"].fillna("").astype(str)
    units["n_items"] = np.where(it.str.len() > 0, it.str.count(r"\|") + 1, 0)
    units["cost_star"] = units["cost"] * units["tier"]
    for c in (3, 4, 5):
        units[f"is{c}"] = (units["cost"] == c).astype(np.int16)
    units["is3star"] = (units["tier"] >= 3).astype(np.int16)
    units["is2star"] = (units["tier"] == 2).astype(np.int16)
    units["is3items"] = (units["n_items"] >= 3).astype(np.int16)
    units["is0items"] = (units["n_items"] == 0).astype(np.int16)

    key = ["match_id", "puuid"]
    g = units.groupby(key, sort=False)
    board_u = pd.DataFrame({
        "units_rows": g.size().astype(np.int32),
        "total_cost": g["cost"].sum(),
        "max_cost": g["cost"].max(),
        "n5": g["is5"].sum(), "n4": g["is4"].sum(), "n3": g["is3"].sum(),
        "n_3star": g["is3star"].sum(), "n_2star": g["is2star"].sum(),
        "star_sum": g["tier"].sum(),
        "cost_star": g["cost_star"].sum(),
        "item_slots": g["n_items"].sum(),
        "n_units_3items": g["is3items"].sum(),
        "n_units_0items": g["is0items"].sum(),
        "cost_unresolved_n": g["cost_unresolved"].sum(),   # D47：费用未解析单位数
    }).reset_index()

    # ---- 羁绊：style 0..4 有序档；style=5 仅 22 行（特殊），并入 4
    traits["style_c"] = traits["style"].clip(upper=4)
    traits["active"] = (traits["style_c"] >= 1).astype(np.int16)
    traits["ge3"] = (traits["style_c"] >= 3).astype(np.int16)
    traits["eq4"] = (traits["style_c"] == 4).astype(np.int16)
    traits["is_unique"] = traits["trait"].str.contains("UniqueTrait").astype(np.int16)
    traits["active_unique"] = traits["active"] * traits["is_unique"]
    traits["units_active"] = traits["num_units"].where(traits["active"] == 1, 0)
    g = traits.groupby(key, sort=False)
    board_t = pd.DataFrame({
        "n_active_traits": g["active"].sum(),
        "max_trait_style": g["style_c"].max(),
        "n_traits_ge3": g["ge3"].sum(),
        "n_traits_style4": g["eq4"].sum(),
        "trait_units_sum": g["units_active"].sum(),
        "max_trait_units": g["units_active"].max(),
        "n_unique_traits": g["active_unique"].sum(),
    }).reset_index()

    # ---- 组装
    df = (parts.merge(matches[["match_id", "patch", "game_length"]], on="match_id", how="inner")
                .merge(board_u, on=key, how="inner")
                .merge(board_t, on=key, how="left"))

    # 羁绊表缺失（该玩家 0 条羁绊行）记 0
    for c in ["n_active_traits", "max_trait_style", "n_traits_ge3", "n_traits_style4",
              "trait_units_sum", "max_trait_units", "n_unique_traits"]:
        df[c] = df[c].fillna(0).astype(np.int32)

    df["mean_cost"] = np.where(df["units_rows"] > 0,
                               df["total_cost"] / df["units_rows"], 0.0)
    df["items_per_unit"] = np.where(df["units_rows"] > 0,
                                    df["item_slots"] / df["units_rows"], 0.0)
    df["top4"] = (df["placement"] <= 4).astype(np.int8)

    # ---- 构成不变特征：match 内百分位（只用同局其他玩家的棋盘量，不用标签）
    for c in PCT_FEATURES:
        df[c + PCT_SUFFIX] = df.groupby("match_id")[c].rank(pct=True, method="average")

    audit = {
        "matches_total": int(len(matches)),
        "matches_by_patch": {p: int((matches["patch"] == p).sum()) for p in PATCH_LABELS},
        "participants_total": int(len(parts)),
        "units_rows_total": int(len(units)),
        "unit_cost_direct_hit_rows": direct_hit,
        "unit_cost_alias_hit_rows": alias_hit,
        "unit_cost_unresolved_rows": unresolved,
        "unit_cost_source_counts": cost_src_counts,
        "cost_unresolved_n": unresolved,
        "unit_cost_source_check_violations": invariant_bad,
        "unit_cost_alias_refs": sorted(
            units.loc[units["cost_source"] == "alias", "cost_ref"].dropna().unique().tolist()),
        "board_cost_unresolved_n_sum": int(df["cost_unresolved_n"].sum()),
        "unit_cost_unresolved_ids": sorted(
            units.loc[miss2, "character_id"].dropna().unique().tolist()),
        "players_without_units": int(len(parts) - len(board_u)),
        "board_rows": int(len(df)),
        "board_rows_by_patch": {p: int((df["patch"] == p).sum()) for p in PATCH_LABELS},
        "players_without_trait_rows": int((df["n_active_traits"] == 0).sum()),
        "augments_non_empty": int(parts["augments"].fillna("").str.len().gt(0).sum()),
        "trait_style5_rows": int((traits["style"] == 5).sum()),
    }
    return df, audit


# ---------------------------------------------------------------- 评估工具

def _rank(a: np.ndarray) -> np.ndarray:
    """平均秩（处理并列）。"""
    a = np.asarray(a)
    _, inv, cnt = np.unique(a, return_inverse=True, return_counts=True)
    cum = np.cumsum(cnt)
    avg = cum - (cnt - 1) / 2.0
    return avg[inv]


def _pearson(x: np.ndarray, y: np.ndarray) -> float:
    x = x - x.mean()
    y = y - y.mean()
    den = np.sqrt((x * x).sum() * (y * y).sum())
    return float((x * y).sum() / den) if den > 0 else float("nan")


def spearman(x, y) -> float:
    return _pearson(_rank(np.asarray(x)), _rank(np.asarray(y)))


def auc(y, p) -> float:
    y = np.asarray(y).astype(bool)
    npos, nneg = int(y.sum()), int((~y).sum())
    if npos == 0 or nneg == 0:
        return float("nan")
    r = _rank(np.asarray(p))
    return float((r[y].sum() - npos * (npos + 1) / 2.0) / (npos * nneg))


def logloss(y, p, eps=1e-6):
    p = np.clip(np.asarray(p), eps, 1 - eps)
    y = np.asarray(y)
    return float(-(y * np.log(p) + (1 - y) * np.log(1 - p)).mean())


def ece(y, p, bins=10):
    """等宽分箱期望校准误差。"""
    y, p = np.asarray(y, float), np.asarray(p, float)
    edges = np.linspace(0, 1, bins + 1)
    idx = np.clip(np.digitize(p, edges[1:-1]), 0, bins - 1)
    tot, n = 0.0, len(y)
    for b in range(bins):
        m = idx == b
        if m.sum() == 0:
            continue
        tot += abs(y[m].mean() - p[m].mean()) * m.sum()
    return float(tot / n)


def calib_table(y, p, bins=10):
    y, p = np.asarray(y, float), np.asarray(p, float)
    edges = np.linspace(0, 1, bins + 1)
    idx = np.clip(np.digitize(p, edges[1:-1]), 0, bins - 1)
    rows = []
    for b in range(bins):
        m = idx == b
        if m.sum() == 0:
            continue
        rows.append({
            "bin": f"[{edges[b]:.1f},{edges[b+1]:.1f})",
            "n": int(m.sum()),
            "pred_mean": float(p[m].mean()),
            "obs_rate": float(y[m].mean()),
            "gap": float(y[m].mean() - p[m].mean()),
        })
    return rows


def placement_deciles(y, pred, bins=10):
    order = np.argsort(pred, kind="mergesort")
    chunks = np.array_split(order, bins)
    return [{
        "decile": i + 1,
        "n": int(len(c)),
        "pred_mean": float(np.asarray(pred)[c].mean()),
        "obs_mean": float(np.asarray(y)[c].mean()),
    } for i, c in enumerate(chunks) if len(c)]


# ---------------------------------------------------------------- 模型

def _standardize(Xtr, Xte):
    mu, sd = Xtr.mean(0), Xtr.std(0)
    sd = np.where(sd == 0, 1.0, sd)
    return (Xtr - mu) / sd, (Xte - mu) / sd


def sigmoid(z):
    return 1.0 / (1.0 + np.exp(-np.clip(z, -35, 35)))


def ridge_fit(X, y, lam=1.0):
    X1 = np.hstack([np.ones((len(X), 1)), X])
    A = X1.T @ X1
    reg = lam * np.eye(X1.shape[1])
    reg[0, 0] = 0.0
    return np.linalg.solve(A + reg, X1.T @ y)


def ridge_logit_fit(X, y, lam=1.0, iters=30):
    X1 = np.hstack([np.ones((len(X), 1)), X])
    w = np.zeros(X1.shape[1])
    pen = np.ones(X1.shape[1])
    pen[0] = 0.0
    for _ in range(iters):
        p = sigmoid(X1 @ w)
        W = np.clip(p * (1 - p), 1e-9, None)
        grad = X1.T @ (p - y) + lam * pen * w
        H = (X1 * W[:, None]).T @ X1 + lam * np.diag(pen)
        step = np.linalg.solve(H, grad)
        w -= step
        if np.abs(step).max() < 1e-8:
            break
    return w


def lin_predict(w, X):
    return w[0] + X @ w[1:]


class HistGBDT:
    """小规模直方图梯度提升树：depth 3、≤64 箱，确定性、单机秒级。

    l2 损失：g = F - y, h = 1；logistic：g = p - y, h = p(1-p)。
    叶值 = -G/(H+λ)，F += lr * 叶值。
    """

    def __init__(self, n_trees=120, depth=3, lr=0.06, loss="l2",
                 l2=1.0, min_leaf=50, bins=64):
        self.n_trees, self.depth, self.lr = n_trees, depth, lr
        self.loss, self.l2, self.min_leaf, self.bins = loss, l2, min_leaf, bins

    def _fit_edges(self, X):
        qs = np.linspace(0, 1, self.bins + 1)[1:-1]
        return [np.unique(np.quantile(X[:, f], qs)) for f in range(X.shape[1])]

    def _bin_apply(self, X, edges):
        B = np.empty(X.shape, dtype=np.uint8)
        for f, e in enumerate(edges):
            B[:, f] = np.searchsorted(e, X[:, f], side="right")
        return B

    def fit(self, X, y):
        n, nf = X.shape
        self.edges = self._fit_edges(X)
        B = self._bin_apply(X, self.edges)
        self.nfeat = nf
        if self.loss == "l2":
            self.F0 = float(np.mean(y))
        else:
            m = float(np.clip(np.mean(y), 1e-6, 1 - 1e-6))
            self.F0 = float(np.log(m / (1 - m)))
        F = np.full(n, self.F0)
        self.trees = []
        self.gain = np.zeros(nf)
        idx_all = np.arange(n)
        for _ in range(self.n_trees):
            if self.loss == "l2":
                g, h = F - y, np.ones(n)
            else:
                p = sigmoid(F)
                g, h = p - y, np.clip(p * (1 - p), 1e-6, None)
            node = self._grow(B, g, h, idx_all, 0)
            upd = np.zeros(n)
            self._apply(node, B, idx_all, upd)
            F += self.lr * upd
            self.trees.append(node)
        return self

    def _grow(self, B, g, h, idx, depth):
        G, H = g[idx].sum(), h[idx].sum()
        leaf = {"v": -G / (H + self.l2)}
        if depth >= self.depth or len(idx) < 2 * self.min_leaf:
            return leaf
        best = None
        for f in range(B.shape[1]):
            b = B[idx, f]
            gh = np.bincount(b, weights=g[idx], minlength=256).astype(np.float64)
            hh = np.bincount(b, weights=h[idx], minlength=256).astype(np.float64)
            cc = np.bincount(b, minlength=256).astype(np.float64)
            cg, ch, ncc = np.cumsum(gh), np.cumsum(hh), np.cumsum(cc)
            nleft, nright = ncc, len(idx) - ncc
            ok = (nleft >= self.min_leaf) & (nright >= self.min_leaf)
            # 只在「当前箱及之前」的真实分界上评分
            occupied = np.bincount(b, minlength=256) > 0
            last_occ = np.where(occupied)[0][-1]
            ok &= np.arange(256) < last_occ
            if not ok.any():
                continue
            score = np.where(
                ok,
                cg ** 2 / (ch + self.l2) + (G - cg) ** 2 / (H - ch + self.l2),
                -np.inf)
            k = int(np.argmax(score))
            if not np.isfinite(score[k]):
                continue
            gain = score[k] - G ** 2 / (H + self.l2)
            if best is None or gain > best[0]:
                best = (gain, f, k)
        if best is None or best[0] <= 1e-12:
            return leaf
        gain, f, k = best
        self.gain[f] += gain
        m = B[idx, f] <= k
        return {
            "f": f, "b": k,
            "l": self._grow(B, g, h, idx[m], depth + 1),
            "r": self._grow(B, g, h, idx[~m], depth + 1),
        }

    def _apply(self, node, B, idx, out):
        if "v" in node:
            out[idx] = node["v"]
            return
        m = B[idx, node["f"]] <= node["b"]
        self._apply(node["l"], B, idx[m], out)
        self._apply(node["r"], B, idx[~m], out)

    def predict(self, X):
        B = self._bin_apply(X, self.edges)
        F = np.full(len(X), self.F0)
        upd = np.zeros(len(X))
        for node in self.trees:
            upd[:] = 0.0
            self._apply(node, B, np.arange(len(X)), upd)
            F += self.lr * upd
        return F if self.loss == "l2" else sigmoid(F)


# ---------------------------------------------------------------- 评估框架

class ClusterEval:
    """按局整群自助法：每次有放回抽 match_id，再拼该局所有行。

    内部按 match_id 稳定排序以便切片；外部传入的预测保持 test 原顺序，
    由 self.order 对齐，避免标签与预测错位。
    """

    def __init__(self, test: pd.DataFrame):
        self.order = np.argsort(test["match_id"].to_numpy(), kind="mergesort")
        t = test.iloc[self.order].reset_index(drop=True)
        self.y_place = t["placement"].to_numpy(float)
        self.y_top4 = t["top4"].to_numpy(float)
        codes, uniq = pd.factorize(t["match_id"], sort=False)
        self.codes, self.uniq = codes, uniq
        self.slices = [np.where(codes == i)[0] for i in range(len(uniq))]
        self.n = len(t)

    def point(self, pred_place, pred_top4):
        pred_place = np.asarray(pred_place, float)[self.order]
        pred_top4 = np.asarray(pred_top4, float)[self.order]
        yp, yt = self.y_place, self.y_top4
        mae = float(np.abs(pred_place - yp).mean())
        rmse = float(np.sqrt(((pred_place - yp) ** 2).mean()))
        per_sp = []
        for s in self.slices:
            if len(s) >= 4 and np.std(pred_place[s]) > 0:
                per_sp.append(spearman(pred_place[s], yp[s]))
        return {
            "mae": mae,
            "rmse": rmse,
            "spearman_global": spearman(pred_place, yp),
            "spearman_within_match_mean": float(np.nanmean(per_sp)) if per_sp else float("nan"),
            "top4_auc": auc(yt, pred_top4),
            "top4_brier": float(((pred_top4 - yt) ** 2).mean()),
            "top4_logloss": logloss(yt, pred_top4),
            "top4_ece10": ece(yt, pred_top4),
            "top4_acc_0.5": float(((pred_top4 >= 0.5) == (yt == 1)).mean()),
            "n_rows": int(len(yp)),
            "n_matches": int(len(self.slices)),
        }

    def bootstrap(self, pred_place, pred_top4, reps=200, seed=SEED):
        rng = np.random.default_rng(seed)
        pred_place = np.asarray(pred_place, float)[self.order]
        pred_top4 = np.asarray(pred_top4, float)[self.order]
        yp, yt = self.y_place, self.y_top4
        m = len(self.uniq)
        # 每局 spearman 预计算一次，自助时按抽中的局取均值
        per_sp = np.array([
            spearman(pred_place[s], yp[s])
            if len(s) >= 4 and np.std(pred_place[s]) > 0 else np.nan
            for s in self.slices])
        acc = {k: [] for k in ("mae", "spearman_global", "spearman_within_match_mean",
                               "top4_auc", "top4_brier")}
        for _ in range(reps):
            draw = rng.integers(0, m, m)
            idx = np.concatenate([self.slices[d] for d in draw])
            acc["mae"].append(float(np.abs(pred_place[idx] - yp[idx]).mean()))
            acc["spearman_global"].append(spearman(pred_place[idx], yp[idx]))
            sub = per_sp[draw]
            acc["spearman_within_match_mean"].append(
                float(np.nanmean(sub)) if np.isfinite(sub).any() else np.nan)
            acc["top4_auc"].append(auc(yt[idx], pred_top4[idx]))
            acc["top4_brier"].append(float(((pred_top4[idx] - yt[idx]) ** 2).mean()))
        out = {}
        for k, v in acc.items():
            v = np.asarray(v, float)
            v = v[np.isfinite(v)]
            if v.size == 0:  # 常量预测下 spearman 无定义
                out[k] = {"lo": None, "hi": None, "boot_mean": None, "reps": 0}
                continue
            out[k] = {
                "lo": float(np.percentile(v, 2.5)),
                "hi": float(np.percentile(v, 97.5)),
                "boot_mean": float(v.mean()),
                "reps": int(len(v)),
            }
        return out


def fit_all(train, test, features, features_m2):
    """返回主模型 {模型名: (pred_place, pred_top4)}、元信息、负对照与 post-hoc 泄漏探针。

    D1 泄漏探针只用终局字段 last_round 量化误用代价，属 post-hoc 诊断，
    不进 predictive 产物（metrics.json / tables.md），单独落盘为 posthoc_leak_probe.json。
    """
    res, meta = {}, {}
    posthoc_res, posthoc_meta = {}, {}

    # B0 常量：训练集中位数名次 / 训练前四率
    med = float(train["placement"].median())
    rate = float(train["top4"].mean())
    res["B0_const"] = (np.full(len(test), med), np.full(len(test), rate))
    meta["B0_const"] = {"placement_stat": med, "top4_rate": rate}

    # B1 费用和单变量：OLS / 单变量 logistic
    x_tr = train[["total_cost"]].to_numpy(float)
    x_te = test[["total_cost"]].to_numpy(float)
    xs_tr, xs_te = _standardize(x_tr, x_te)
    w = ridge_fit(xs_tr, train["placement"].to_numpy(float), lam=0.0)
    wl = ridge_logit_fit(xs_tr, train["top4"].to_numpy(float), lam=0.0)
    res["B1_costsum"] = (lin_predict(w, xs_te), sigmoid(wl[0] + xs_te @ wl[1:]))
    meta["B1_costsum"] = {"coef_per_sd_placement": float(w[1]),
                          "coef_per_sd_top4_logit": float(wl[1])}

    # B2 全特征线性（岭）
    Xtr = train[features].to_numpy(float)
    Xte = test[features].to_numpy(float)
    Ztr, Zte = _standardize(Xtr, Xte)
    w = ridge_fit(Ztr, train["placement"].to_numpy(float), lam=1.0)
    wl = ridge_logit_fit(Ztr, train["top4"].to_numpy(float), lam=1.0)
    res["B2_ridge"] = (lin_predict(w, Zte), sigmoid(wl[0] + Zte @ wl[1:]))
    meta["B2_ridge"] = {"lam": 1.0,
                        "top5_abs_coef_placement": sorted(
                            [(features[i], float(w[i + 1])) for i in range(len(features))],
                            key=lambda t: -abs(t[1]))[:5]}

    # M1 GBDT 原始特征
    gb = HistGBDT().fit(Xtr, train["placement"].to_numpy(float))
    gbl = HistGBDT(loss="logistic").fit(Xtr, train["top4"].to_numpy(float))
    res["M1_gbdt"] = (gb.predict(Xte), gbl.predict(Xte))
    imp = gb.gain / max(gb.gain.sum(), 1e-9)
    meta["M1_gbdt"] = {"n_trees": gb.n_trees, "depth": gb.depth, "lr": gb.lr,
                       "min_leaf": gb.min_leaf, "l2": gb.l2, "bins": gb.bins,
                       "importance_all": {features[i]: float(imp[i])
                                          for i in range(len(features))},
                       "importance_top10": sorted(
                           [(features[i], float(imp[i])) for i in range(len(features))],
                           key=lambda t: -t[1])[:10]}

    # M2 GBDT + match 内百分位（构成不变）
    Xtr2 = train[features_m2].to_numpy(float)
    Xte2 = test[features_m2].to_numpy(float)
    gb2 = HistGBDT().fit(Xtr2, train["placement"].to_numpy(float))
    gb2l = HistGBDT(loss="logistic").fit(Xtr2, train["top4"].to_numpy(float))
    res["M2_gbdt_pct"] = (gb2.predict(Xte2), gb2l.predict(Xte2))
    imp2 = gb2.gain / max(gb2.gain.sum(), 1e-9)
    meta["M2_gbdt_pct"] = {
        "importance_all": {features_m2[i]: float(imp2[i])
                           for i in range(len(features_m2))},
        "importance_top10": sorted(
            [(features_m2[i], float(imp2[i])) for i in range(len(features_m2))],
            key=lambda t: -t[1])[:10]}

    # D1 泄漏探针（post-hoc 诊断，不是预测用途）：加入 last_round 量化误用代价。
    # 与主模型 res/meta 隔离，只写 posthoc_leak_probe.json，禁止进入 predictive 产物。
    Xtr3 = np.column_stack([Xtr, train["last_round"].to_numpy(float)])
    Xte3 = np.column_stack([Xte, test["last_round"].to_numpy(float)])
    gb3 = HistGBDT().fit(Xtr3, train["placement"].to_numpy(float))
    gb3l = HistGBDT(loss="logistic").fit(Xtr3, train["top4"].to_numpy(float))
    posthoc_res["D1_leak_probe"] = (gb3.predict(Xte3), gb3l.predict(Xte3))
    posthoc_meta["D1_leak_probe"] = {
        "temporal_class": "posthoc_terminal_leak",
        "predictive_use": "prohibited",
        "leak_fields_used": ["last_round"],
        "note": "仅 post-hoc 诊断，量化泄漏代价；不是预测模型，禁止作为交付/暴露产物",
    }

    # C1 负对照：训练标签置换（多种子）。期望 MAE≈2.0、AUC≈0.5。
    # 注意：特征高度共线（同指「棋盘强度」），噪声拟合出的预测仍近似落在主方向上，
    # 符号随机，故单次置换的 AUC 可能明显偏离 0.5，必须看多种子均值。
    neg = []
    for s in range(NEG_SEEDS):
        rng = np.random.default_rng(100 + s)
        ys = rng.permutation(train["placement"].to_numpy(float))
        yt = rng.permutation(train["top4"].to_numpy(float))
        g = HistGBDT().fit(Xtr, ys)
        gl = HistGBDT(loss="logistic").fit(Xtr, yt)
        pp, pt = g.predict(Xte), gl.predict(Xte)
        neg.append({
            "seed": 100 + s,
            "auc": auc(test["top4"].to_numpy(float), pt),
            "mae": float(np.abs(pp - test["placement"].to_numpy(float)).mean()),
        })

    return res, meta, neg, posthoc_res, posthoc_meta


# ---------------------------------------------------------------- 报告

def _json_safe(o):
    """把 NaN/Inf 转成 null，保证输出是合法 JSON。"""
    if isinstance(o, dict):
        return {k: _json_safe(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_json_safe(v) for v in o]
    if isinstance(o, float) and not math.isfinite(o):
        return None
    return o


def md_tables(results, calib, deciles, meta, neg=None) -> str:
    L = []
    L.append("## 表 A：测试集（%s）指标点估计\n" % TEST_PATCH)
    L.append("| 模型 | MAE | RMSE | Spearman(全局) | Spearman(局内均值) | top4 AUC | Brier | LogLoss | ECE(10) |")
    L.append("|---|---|---|---|---|---|---|---|---|")
    def g(v):
        return "—" if v is None or (isinstance(v, float) and not math.isfinite(v)) else f"{v:.4f}"
    for name, r in results.items():
        L.append(f"| {name} | {g(r['mae'])} | {g(r['rmse'])} | "
                 f"{g(r['spearman_global'])} | {g(r['spearman_within_match_mean'])} | "
                 f"{g(r['top4_auc'])} | {g(r['top4_brier'])} | "
                 f"{g(r['top4_logloss'])} | {g(r['top4_ece10'])} |")

    L.append("\n## 表 B：按局整群自助法 95% CI\n")
    L.append("| 模型 | MAE [lo,hi] | Spearman(全局) | Spearman(局内) | top4 AUC | Brier |")
    L.append("|---|---|---|---|---|---|")
    for name, r in results.items():
        b = r.get("ci", {})
        def f(k):
            if k not in b or b[k]["lo"] is None:
                return g(r.get(k))
            return f"{r[k]:.4f} [{b[k]['lo']:.4f}, {b[k]['hi']:.4f}]"
        L.append(f"| {name} | {f('mae')} | {f('spearman_global')} | "
                 f"{f('spearman_within_match_mean')} | {f('top4_auc')} | {f('top4_brier')} |")

    L.append("\n## 表 C：top4 概率分箱校准（M1_gbdt）\n")
    L.append("| 概率箱 | n | 预测均值 | 实测前四率 | 差 |")
    L.append("|---|---|---|---|---|")
    for r in calib:
        L.append(f"| {r['bin']} | {r['n']} | {r['pred_mean']:.4f} | "
                 f"{r['obs_rate']:.4f} | {r['gap']:+.4f} |")

    L.append("\n## 表 D：名次预测十分位（M1_gbdt）\n")
    L.append("| 十分位 | n | 预测名次均值 | 实测名次均值 |")
    L.append("|---|---|---|---|")
    for r in deciles:
        L.append(f"| {r['decile']} | {r['n']} | {r['pred_mean']:.3f} | {r['obs_mean']:.3f} |")

    L.append("\n## 表 E：M1 特征重要性（GBDT 增益占比，前 10）\n")
    L.append("| 特征 | 增益占比 |")
    L.append("|---|---|")
    for f, v in meta["M1_gbdt"]["importance_top10"]:
        L.append(f"| {f} | {v:.4f} |")

    L.append("\n## 表 F：M2（构成不变）特征重要性（前 10）\n")
    L.append("| 特征 | 增益占比 |")
    L.append("|---|---|")
    for f, v in meta["M2_gbdt_pct"]["importance_top10"]:
        L.append(f"| {f} | {v:.4f} |")
    if neg:
        L.append("\n## 表 G：负对照（训练标签置换后重训 M1，测试集 %s）\n" % TEST_PATCH)
        L.append("| 种子 | MAE | top4 AUC |")
        L.append("|---|---|---|")
        for n in neg:
            L.append(f"| {n['seed']} | {n['mae']:.4f} | {n['auc']:.4f} |")
        L.append(f"| 均值 | {np.mean([n['mae'] for n in neg]):.4f} | "
                 f"{np.mean([n['auc'] for n in neg]):.4f} |")
    return "\n".join(L) + "\n"


def main():
    global SNAPSHOT
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=".")
    ap.add_argument("--out", default="state/model_v2")
    ap.add_argument("--snapshot", default=SNAPSHOT)
    ap.add_argument("--boot", type=int, default=200)
    args = ap.parse_args()
    SNAPSHOT = args.snapshot

    t0 = time.time()
    root = os.path.abspath(args.root)
    df, audit = build_board(root)
    outdir = os.path.join(root, args.out)
    os.makedirs(outdir, exist_ok=True)

    tr = df[df["patch"] == TRAIN_PATCH].reset_index(drop=True)
    te = df[df["patch"] == TEST_PATCH].reset_index(drop=True)
    features_m2 = FEATURES + [c + PCT_SUFFIX for c in PCT_FEATURES]

    res_raw, meta, neg, posthoc_raw, posthoc_meta = fit_all(tr, te, FEATURES, features_m2)

    ev = ClusterEval(te)
    results = {}
    calib = deciles = None
    for name, (pp, pt) in res_raw.items():
        r = ev.point(pp, pt)
        if args.boot > 0:
            r["ci"] = ev.bootstrap(pp, pt, reps=args.boot)
        results[name] = r
        if name == "M1_gbdt":
            calib = calib_table(te["top4"].values, pt)
            deciles = placement_deciles(te["placement"].values, pp)

    # post-hoc 泄漏探针单独评估，绝不混入 results/smoke_example/predictive 产物
    posthoc_results = {}
    for name, (pp, pt) in posthoc_raw.items():
        r = ev.point(pp, pt)
        if args.boot > 0:
            r["ci"] = ev.bootstrap(pp, pt, reps=args.boot)
        posthoc_results[name] = r

    # C2 同 patch 对照：19.2 内按局 50/50 集团切分，用于区分「patch 漂移」与「模型容量」
    rng = np.random.default_rng(SEED + 7)
    mids = te["match_id"].unique()
    half = set(mids[rng.random(len(mids)) < 0.5])
    a = te[te["match_id"].isin(half)].reset_index(drop=True)
    b = te[~te["match_id"].isin(half)].reset_index(drop=True)
    ga = HistGBDT().fit(a[FEATURES].to_numpy(float), a["placement"].to_numpy(float))
    gal = HistGBDT(loss="logistic").fit(a[FEATURES].to_numpy(float),
                                        a["top4"].to_numpy(float))
    pa, pal = ga.predict(b[FEATURES].to_numpy(float)), gal.predict(b[FEATURES].to_numpy(float))
    in_patch = {
        "design": "%s 内按 match_id 随机对半（集团切分），M1 同超参" % TEST_PATCH,
        "train_matches": int(a["match_id"].nunique()),
        "test_matches": int(b["match_id"].nunique()),
        "train_rows": int(len(a)), "test_rows": int(len(b)),
        "mae": float(np.abs(pa - b["placement"].to_numpy(float)).mean()),
        "spearman": spearman(pa, b["placement"].to_numpy(float)),
        "top4_auc": auc(b["top4"].to_numpy(float), pal),
    }

    elapsed = time.time() - t0
    # 可复算单样本：测试集首行的特征与各模型预测
    i = 0
    smoke = {
        "row": i, "match_id": str(te.loc[i, "match_id"]), "puuid": te.loc[i, "puuid"],
        "placement": int(te.loc[i, "placement"]),
        "features": {f: float(te.loc[i, f]) for f in FEATURES},
        "pred_place": {k: float(v[0][i]) for k, v in res_raw.items()},
        "pred_top4": {k: float(v[1][i]) for k, v in res_raw.items()},
    }
    # D47 复跑对照：pre 为 D47 落地前 state/model_v2/metrics.json 的 M1 点估计
    pre_d47 = {"mae": 0.9855, "spearman_within_match_mean": 0.8600, "top4_auc": 0.9305}
    post_d47 = {"mae": results["M1_gbdt"]["mae"],
                "spearman_within_match_mean": results["M1_gbdt"]["spearman_within_match_mean"],
                "top4_auc": results["M1_gbdt"]["top4_auc"]}
    d47_compare = {
        "pre_d47": pre_d47,
        "post_d47": post_d47,
        "delta": {k: post_d47[k] - pre_d47[k] for k in pre_d47},
        "threshold": 0.01,
        "keep_original_model": all(abs(post_d47[k] - pre_d47[k]) < 0.01 for k in pre_d47),
        "note": "同一 %s→%s 划分与超参；D47 只增加 cost_source/cost_ref 溯源，不改变已解析费用取值" % (TRAIN_PATCH, TEST_PATCH),
    }
    out = {
        "generated_at": pd.Timestamp.now(tz="Asia/Shanghai").isoformat(),
        "snapshot": SNAPSHOT,
        "patch_boundary_ms": PATCH_19_2_MS,
        "split": {
            "train": {"patch": TRAIN_PATCH, "rows": int(len(tr)),
                      "matches": int(tr["match_id"].nunique()),
                      "top4_rate": float(tr["top4"].mean()),
                      "placement_mean": float(tr["placement"].mean())},
            "test": {"patch": TEST_PATCH, "rows": int(len(te)),
                     "matches": int(te["match_id"].nunique()),
                     "top4_rate": float(te["top4"].mean()),
                     "placement_mean": float(te["placement"].mean())},
        },
        "audit": audit,
        "d47_rerun_compare": d47_compare,
        "features": FEATURES,
        "features_m2_extra": [c + PCT_SUFFIX for c in PCT_FEATURES],
        "feature_doc": {k: {"source": v[0], "note": v[1]}
                        for k, v in FEATURE_DOC.items()},
        "models": meta,
        "results": results,
        "temporal_use": "posthoc_terminal_retrodiction",
        "posthoc_leak_probe_artifact": os.path.join(args.out, "leak_probe_posthoc.json"),
        "evidence_grade": "MECHANISM_ONLY",
        "claim_scope": "已知终局棋盘（淘汰时 / 冠军终局）的名次解释（retrodiction），不是赛前或局中预测",
        "predictive_use": "prohibited",
        "floor_comparison_allowed": False,
        "claim_note": "0.9855 不得与 2.0 无信息地板并列读作预测效果；24 个特征赛前均不可得，赛前合法基线仅比地板低 0.0035。见 state/model_v2_leak_check.md LK-01（P0，D52 已修复）。",
        "leak_audit_ref": "state/model_v2_leak_check.md#LK-01",
        "calibration_top4_M1": calib,
        "placement_deciles_M1": deciles,
        "in_patch_control": in_patch,
        "smoke_example": smoke,
        "negative_control": {
            "design": "训练标签整体置换后重训 M1（5 个种子），在 %s 测试集上评估" % TEST_PATCH,
            "per_seed": neg,
            "mean_auc": float(np.mean([n["auc"] for n in neg])),
            "mean_mae": float(np.mean([n["mae"] for n in neg])),
            "auc_range": [float(np.min([n["auc"] for n in neg])),
                          float(np.max([n["auc"] for n in neg]))],
        },
        "bootstrap": {"cluster": "match_id", "reps": args.boot, "seed": SEED},
        "elapsed_sec": round(elapsed, 1),
        "unidentifiable": [
            "站位（无棋盘坐标；fact_tft_lineup_board 只有官方攻略站位，非实战）",
            "逐回合 / 阶段快照（快照只存终局）",
            "强化（snapshot augments 全空，match-v1 不返回；官方强化榜 101 受限）",
            "装备身份（只统计槽位数；同名装备重复计槽，见 match_semantics_audit §4）",
            "单位血量 / 伤害 / 击杀（淘汰时点原始字段未随旧快照落盘，total_damage 恒 0）",
            "对局中操作（D 牌次数、金币收入、连胜连败、海克斯选择顺序）",
        ],
    }
    with open(os.path.join(outdir, "metrics.json"), "w") as f:
        json.dump(_json_safe(out), f, ensure_ascii=False, indent=1)

    # 回归守卫：predictive 产物（metrics.json）不得出现任何泄漏字段名
    metrics_txt = open(os.path.join(outdir, "metrics.json"), encoding="utf-8").read()
    for _f in ("last_round", "time_eliminated", "elim_ratio"):
        if _f in metrics_txt:
            raise SystemExit("LK01_LEAK_FIELD_FORBIDDEN predictive_artifact=metrics.json field=%s" % _f)

    posthoc_out = {
        "use": "posthoc_diagnostic_only",
        "predictive_use": "prohibited",
        "temporal_class": "posthoc_terminal_leak",
        "note": "D1 泄漏探针：仅量化把 last_round 当特征时的误用代价，不是预测模型，不进入 metrics.json/tables.md",
        "models": posthoc_meta,
        "results": posthoc_results,
        "leak_audit_ref": "state/model_v2_leak_check.md#LK-01",
    }
    with open(os.path.join(outdir, "leak_probe_posthoc.json"), "w") as f:
        json.dump(_json_safe(posthoc_out), f, ensure_ascii=False, indent=1)

    tables = md_tables(results, calib, deciles, meta, neg)
    with open(os.path.join(outdir, "tables.md"), "w") as f:
        f.write(tables)

    # 屏幕摘要
    print(json.dumps({
        "split": out["split"],
        "results": {k: {kk: (round(vv, 4) if isinstance(vv, float) else vv)
                        for kk, vv in v.items() if kk != "ci"}
                    for k, v in results.items()},
        "elapsed_sec": out["elapsed_sec"],
        "out": outdir,
    }, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
