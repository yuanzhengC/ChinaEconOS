"""混合多路召回与三级置信度仲裁引擎（``EntityMatcher`` 与 ``apply_review_decisions``）。

匹配阶梯：
- **Tier 1（确定性精确匹配）**：USCC 精确命中 / 归一化全称精确命中 / 企业曾用名谱系图命中；
- **Tier 2（高置信混合打分）**：字符 N-gram TF-IDF 余弦相似度 + 核心字号编辑距离相似度 + 显式冲突惩罚；
- **Tier 3（灰区复核队列与仲裁闭环）**：分数处于 ``[low_threshold, high_threshold)`` 的样本输出至
  ``review_queue.csv``，可通过 ``apply_review_decisions()`` 将人工或 AI Agent 裁决确定性合入结果表。

硬性不变量：
- 总公司 vs 分公司、跨分支机构绝不自动合并；
- 跨省同名无关联企业施加显著惩罚防止误配；
- 全链路保证 ``AuditReport.dropped_rows == 0``，严禁静默丢弃任何未匹配或灰区记录。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

import numpy as np
import pandas as pd
from scipy.sparse import csr_matrix

from chinaecon_os.core.models import (
    AuditEvent,
    AuditReport,
    AuditSeverity,
    EntityMatchCandidate,
    MatchStatus,
)
from chinaecon_os.entity_resolver.alias_graph import FirmAliasGraph
from chinaecon_os.entity_resolver.models import (
    EntityMatchAudit,
    MatchTier,
    NormalizedFirmName,
    ReviewQueueItem,
)
from chinaecon_os.entity_resolver.normalizer import normalize_firm_name, normalize_uscc


def levenshtein_distance(a: str, b: str) -> int:
    """计算两个字符串的精确 Levenshtein 编辑距离。"""
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    if len(a) < len(b):
        a, b = b, a

    previous = list(range(len(b) + 1))
    for i, ch_a in enumerate(a, start=1):
        current = [i]
        for j, ch_b in enumerate(b, start=1):
            cost = 0 if ch_a == ch_b else 1
            current.append(
                min(
                    previous[j] + 1,      # 删除
                    current[j - 1] + 1,   # 插入
                    previous[j - 1] + cost,  # 替换
                )
            )
        previous = current
    return previous[-1]


def levenshtein_similarity(a: str, b: str) -> float:
    """归一化编辑距离相似度，取值范围 ``[0.0, 1.0]``。"""
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    dist = levenshtein_distance(a, b)
    return max(0.0, 1.0 - dist / max(len(a), len(b)))


def _extract_char_ngrams(text: str, ngram_range: tuple[int, int] = (2, 3)) -> list[str]:
    """抽取字符 N-gram 特征列表（对短字符串自动回退至单字特征）。"""
    if not text:
        return []
    n_min, n_max = ngram_range
    if len(text) < n_min:
        return [text]
    grams: list[str] = []
    for n in range(n_min, min(n_max, len(text)) + 1):
        for idx in range(len(text) - n + 1):
            grams.append(text[idx : idx + n])
    return grams


def compute_char_tfidf_cosine_matrix(
    left_texts: list[str],
    right_texts: list[str],
) -> np.ndarray:
    """使用 ``scipy.sparse`` 计算左右文本集合的字符 N-gram TF-IDF 余弦相似度矩阵。"""
    n_left = len(left_texts)
    n_right = len(right_texts)
    if n_left == 0 or n_right == 0:
        return np.zeros((n_left, n_right), dtype=np.float64)

    all_docs = left_texts + right_texts
    vocab: dict[str, int] = {}
    doc_grams: list[list[str]] = []
    df_counts: dict[int, int] = {}

    for doc in all_docs:
        grams = _extract_char_ngrams(doc)
        doc_grams.append(grams)
        seen_ids: set[int] = set()
        for g in grams:
            gid = vocab.get(g)
            if gid is None:
                gid = len(vocab)
                vocab[g] = gid
            if gid not in seen_ids:
                df_counts[gid] = df_counts.get(gid, 0) + 1
                seen_ids.add(gid)

    if not vocab:
        return np.zeros((n_left, n_right), dtype=np.float64)

    total_docs = len(all_docs)
    idf = np.zeros(len(vocab), dtype=np.float64)
    for gid, df_val in df_counts.items():
        idf[gid] = np.log((1.0 + total_docs) / (1.0 + df_val)) + 1.0

    rows: list[int] = []
    cols: list[int] = []
    vals: list[float] = []
    for doc_idx, grams in enumerate(doc_grams):
        if not grams:
            continue
        tf_local: dict[int, int] = {}
        for g in grams:
            gid = vocab[g]
            tf_local[gid] = tf_local.get(gid, 0) + 1
        vec_vals = np.array([tf_local[gid] * idf[gid] for gid in tf_local], dtype=np.float64)
        norm = float(np.linalg.norm(vec_vals))
        if norm <= 0.0:
            continue
        for gid, val in zip(tf_local.keys(), vec_vals / norm):
            rows.append(doc_idx)
            cols.append(gid)
            vals.append(float(val))

    tfidf_mat = csr_matrix((vals, (rows, cols)), shape=(total_docs, len(vocab)), dtype=np.float64)
    left_mat = tfidf_mat[:n_left]
    right_mat = tfidf_mat[n_left:]
    sim_matrix = (left_mat @ right_mat.T).toarray()
    return np.clip(sim_matrix, 0.0, 1.0)


@dataclass(slots=True)
class EntityMatchResult:
    """``EntityMatcher`` 返回的完整匹配与审计结果容器。"""

    matches_df: pd.DataFrame
    review_queue_df: pd.DataFrame
    candidates: list[EntityMatchCandidate]
    review_items: list[ReviewQueueItem]
    audit: EntityMatchAudit


class EntityMatcher:
    """中文企业多源实体消歧与三级置信度仲裁引擎。"""

    def __init__(
        self,
        alias_graph: FirmAliasGraph | None = None,
        *,
        high_threshold: float = 0.82,
        low_threshold: float = 0.58,
        cross_province_penalty: float = 0.45,
        industry_mismatch_penalty: float = 0.08,
    ) -> None:
        if not (0.0 < low_threshold < high_threshold <= 1.0):
            raise ValueError(
                f"阈值配置非法：需满足 0 < low_threshold ({low_threshold}) < high_threshold ({high_threshold}) <= 1"
            )
        self.alias_graph = alias_graph if alias_graph is not None else FirmAliasGraph.from_seeds()
        self.high_threshold = high_threshold
        self.low_threshold = low_threshold
        self.cross_province_penalty = cross_province_penalty
        self.industry_mismatch_penalty = industry_mismatch_penalty

    def match_dataframes(
        self,
        left_df: pd.DataFrame,
        right_df: pd.DataFrame,
        *,
        left_col: str,
        right_col: str,
        left_id_col: str | None = None,
        right_id_col: str | None = None,
        left_uscc_col: str | None = None,
        right_uscc_col: str | None = None,
        run_id: str | None = None,
        ledger: Any | None = None,
        left_file: str | Path | None = None,
        right_file: str | Path | None = None,
        matches_file: str | Path | None = None,
        review_queue_file: str | Path | None = None,
        parent_step_ids: Sequence[str] | None = None,
    ) -> EntityMatchResult:
        """执行左右双表企业多源实体匹配，输出匹配明细表、灰区复核队列与严格审计报告。"""
        if left_col not in left_df.columns:
            raise ValueError(f"左表缺少企业名称列: {left_col!r}")
        if right_col not in right_df.columns:
            raise ValueError(f"右表缺少企业名称列: {right_col!r}")
        for col, df_ref, side in (
            (left_id_col, left_df, "左表"),
            (left_uscc_col, left_df, "左表"),
            (right_id_col, right_df, "右表"),
            (right_uscc_col, right_df, "右表"),
        ):
            if col is not None and col not in df_ref.columns:
                raise ValueError(f"{side}缺少指定列: {col!r}")

        batch_id = run_id or f"entity_match_{uuid4().hex[:10]}"

        # 预处理左右实体集合（保留全部行，严禁静默丢弃空值）
        left_ids = [
            str(left_df.iloc[i][left_id_col]) if left_id_col is not None else f"L_{i + 1:04d}"
            for i in range(len(left_df))
        ]
        right_ids = [
            str(right_df.iloc[j][right_id_col]) if right_id_col is not None else f"R_{j + 1:04d}"
            for j in range(len(right_df))
        ]

        left_raw_names = [
            "" if pd.isna(left_df.iloc[i][left_col]) else str(left_df.iloc[i][left_col])
            for i in range(len(left_df))
        ]
        right_raw_names = [
            "" if pd.isna(right_df.iloc[j][right_col]) else str(right_df.iloc[j][right_col])
            for j in range(len(right_df))
        ]

        left_parsed = [normalize_firm_name(name) for name in left_raw_names]
        right_parsed = [normalize_firm_name(name) for name in right_raw_names]

        left_usccs = [
            normalize_uscc(None if left_uscc_col is None or pd.isna(left_df.iloc[i][left_uscc_col]) else left_df.iloc[i][left_uscc_col])
            for i in range(len(left_df))
        ]
        right_usccs = [
            normalize_uscc(None if right_uscc_col is None or pd.isna(right_df.iloc[j][right_uscc_col]) else right_df.iloc[j][right_uscc_col])
            for j in range(len(right_df))
        ]

        # 建立右表确定性索引（Tier 1 加速）
        right_uscc_index: dict[str, int] = {}
        right_norm_index: dict[str, int] = {}
        right_canonical_index: dict[str, list[int]] = {}
        for j, (rp, ru) in enumerate(zip(right_parsed, right_usccs)):
            if ru and ru not in right_uscc_index:
                right_uscc_index[ru] = j
            if rp.normalized_name and rp.normalized_name not in right_norm_index:
                right_norm_index[rp.normalized_name] = j
            alias_rec = self.alias_graph.resolve_canonical(rp, uscc=ru)
            if alias_rec is not None:
                right_canonical_index.setdefault(alias_rec.canonical_id, []).append(j)

        # 预计算字符 N-gram TF-IDF 余弦相似度矩阵（聚焦去除法定组织后缀后的主体文本）
        left_tfidf_texts = [p.base_name_no_suffix or p.normalized_name for p in left_parsed]
        right_tfidf_texts = [p.base_name_no_suffix or p.normalized_name for p in right_parsed]
        tfidf_sim_mat = compute_char_tfidf_cosine_matrix(left_tfidf_texts, right_tfidf_texts)

        match_rows: list[dict[str, Any]] = []
        candidates: list[EntityMatchCandidate] = []
        review_items: list[ReviewQueueItem] = []

        tier1_count = 0
        tier2_count = 0
        tier3_count = 0
        branch_iso_count = 0
        cross_prov_count = 0
        unmatched_count = 0
        review_seq = 0

        for i in range(len(left_df)):
            lid = left_ids[i]
            lname = left_raw_names[i]
            lp = left_parsed[i]
            lu = left_usccs[i]

            if not lp.normalized_name and not lu:
                unmatched_count += 1
                cand = EntityMatchCandidate(
                    source_id=lid,
                    target_id=None,
                    match_rule=MatchTier.UNMATCHED.value,
                    confidence=0.0,
                    status=MatchStatus.UNMATCHED,
                    evidence={"reason": "左表企业名与 USCC 均为空值"},
                )
                candidates.append(cand)
                match_rows.append(
                    self._build_match_row(
                        left_id=lid,
                        left_name=lname,
                        left_norm=lp.normalized_name,
                        right_id=None,
                        right_name=None,
                        tier=MatchTier.UNMATCHED,
                        status=MatchStatus.UNMATCHED,
                        confidence=0.0,
                        tfidf_score=0.0,
                        brand_score=0.0,
                        conflict_reason="左表企业名与 USCC 均为空值",
                        review_id=None,
                    )
                )
                continue

            # --- Tier 1A：USCC 精确命中 ---
            if lu and lu in right_uscc_index:
                j = right_uscc_index[lu]
                tier1_count += 1
                cand = EntityMatchCandidate(
                    source_id=lid,
                    target_id=right_ids[j],
                    match_rule=MatchTier.TIER1_USCC.value,
                    confidence=1.0,
                    status=MatchStatus.EXACT,
                    evidence={"uscc": lu, "left_norm": lp.normalized_name, "right_norm": right_parsed[j].normalized_name},
                )
                candidates.append(cand)
                match_rows.append(
                    self._build_match_row(
                        left_id=lid,
                        left_name=lname,
                        left_norm=lp.normalized_name,
                        right_id=right_ids[j],
                        right_name=right_raw_names[j],
                        tier=MatchTier.TIER1_USCC,
                        status=MatchStatus.EXACT,
                        confidence=1.0,
                        tfidf_score=float(tfidf_sim_mat[i, j]),
                        brand_score=levenshtein_similarity(lp.brand_core, right_parsed[j].brand_core),
                        conflict_reason="",
                        review_id=None,
                    )
                )
                continue

            # --- Tier 1B：归一化全称精确命中 ---
            if lp.normalized_name and lp.normalized_name in right_norm_index:
                j = right_norm_index[lp.normalized_name]
                tier1_count += 1
                cand = EntityMatchCandidate(
                    source_id=lid,
                    target_id=right_ids[j],
                    match_rule=MatchTier.TIER1_EXACT.value,
                    confidence=1.0,
                    status=MatchStatus.EXACT,
                    evidence={"normalized_name": lp.normalized_name},
                )
                candidates.append(cand)
                match_rows.append(
                    self._build_match_row(
                        left_id=lid,
                        left_name=lname,
                        left_norm=lp.normalized_name,
                        right_id=right_ids[j],
                        right_name=right_raw_names[j],
                        tier=MatchTier.TIER1_EXACT,
                        status=MatchStatus.EXACT,
                        confidence=1.0,
                        tfidf_score=1.0,
                        brand_score=1.0,
                        conflict_reason="",
                        review_id=None,
                    )
                )
                continue

            # --- Tier 1C：企业曾用名/简称谱系图命中（严守分支隔离） ---
            left_alias = self.alias_graph.resolve_canonical(lp, uscc=lu)
            alias_hit_idx: int | None = None
            if left_alias is not None and left_alias.canonical_id in right_canonical_index:
                for cand_j in right_canonical_index[left_alias.canonical_id]:
                    rp = right_parsed[cand_j]
                    if lp.is_branch == rp.is_branch and lp.branch_label == rp.branch_label:
                        alias_hit_idx = cand_j
                        break

            if alias_hit_idx is not None:
                j = alias_hit_idx
                tier1_count += 1
                assert left_alias is not None
                cand = EntityMatchCandidate(
                    source_id=lid,
                    target_id=right_ids[j],
                    match_rule=MatchTier.TIER1_ALIAS.value,
                    confidence=0.98,
                    status=MatchStatus.DETERMINISTIC,
                    evidence={
                        "canonical_id": left_alias.canonical_id,
                        "canonical_name": left_alias.canonical_name,
                        "left_norm": lp.normalized_name,
                        "right_norm": right_parsed[j].normalized_name,
                    },
                )
                candidates.append(cand)
                match_rows.append(
                    self._build_match_row(
                        left_id=lid,
                        left_name=lname,
                        left_norm=lp.normalized_name,
                        right_id=right_ids[j],
                        right_name=right_raw_names[j],
                        tier=MatchTier.TIER1_ALIAS,
                        status=MatchStatus.DETERMINISTIC,
                        confidence=0.98,
                        tfidf_score=float(tfidf_sim_mat[i, j]),
                        brand_score=levenshtein_similarity(lp.brand_core, right_parsed[j].brand_core),
                        conflict_reason="",
                        review_id=None,
                    )
                )
                continue

            # --- Tier 2 & Tier 3：混合召回打分 + 显式冲突惩罚/硬隔离 ---
            best_valid: dict[str, Any] | None = None
            branch_blocked_candidate: dict[str, Any] | None = None
            cross_prov_hit_for_row = False

            for j in range(len(right_df)):
                rp = right_parsed[j]
                if not rp.normalized_name:
                    continue

                tfidf_s = float(tfidf_sim_mat[i, j])
                brand_s = levenshtein_similarity(lp.brand_core, rp.brand_core)

                # 硬隔离 1：总公司 vs 分公司，或不同分支机构
                if lp.is_branch != rp.is_branch or (
                    lp.is_branch and rp.is_branch and lp.branch_label != rp.branch_label
                ):
                    parent_sim = levenshtein_similarity(
                        lp.parent_normalized_name or lp.normalized_name,
                        rp.parent_normalized_name or rp.normalized_name,
                    )
                    if brand_s >= 0.8 or parent_sim >= 0.85:
                        conflict_tag = (
                            "branch_headquarters_conflict"
                            if lp.is_branch != rp.is_branch
                            else "different_branch_conflict"
                        )
                        if branch_blocked_candidate is None or parent_sim > branch_blocked_candidate["parent_sim"]:
                            branch_blocked_candidate = {
                                "j": j,
                                "parent_sim": parent_sim,
                                "tfidf_score": tfidf_s,
                                "brand_score": brand_s,
                                "reason": (
                                    f"{conflict_tag}: 禁止将分支机构({lp.branch_label or rp.branch_label})与"
                                    f"{'总公司' if lp.is_branch != rp.is_branch else '另一分支机构'}合并"
                                ),
                            }
                    continue

                # 混合基础得分：核心字号占 55%，去后缀主体字符 N-gram TF-IDF 占 45%
                raw_score = 0.55 * brand_s + 0.45 * tfidf_s
                penalties = 0.0
                reasons: list[str] = []

                # 显式惩罚 1：跨省同名无关联冲突
                if (
                    lp.province_code is not None
                    and rp.province_code is not None
                    and lp.province_code != rp.province_code
                ):
                    penalties += self.cross_province_penalty
                    reasons.append(
                        f"cross_province_conflict({lp.province_city or lp.province_code} vs {rp.province_city or rp.province_code})"
                    )
                    if brand_s >= 0.8:
                        cross_prov_hit_for_row = True

                # 显式惩罚 2：同字号但行业描述存在显著差异（倾向送入 Tier 3 灰区复核而非盲目自动合并）
                same_industry_bonus = 0.0
                if lp.industry_desc and rp.industry_desc:
                    ind_sim = levenshtein_similarity(lp.industry_desc, rp.industry_desc)
                    if ind_sim < 0.35:
                        penalties += self.industry_mismatch_penalty
                        reasons.append(f"行业描述差异({lp.industry_desc} vs {rp.industry_desc})")
                    elif (
                        lp.province_code is not None
                        and lp.province_code == rp.province_code
                        and brand_s >= 0.95
                        and ind_sim >= 0.5
                    ):
                        same_industry_bonus = 0.05
                elif (
                    lp.province_code is not None
                    and lp.province_code == rp.province_code
                    and brand_s >= 0.95
                    and tfidf_s >= 0.70
                ):
                    same_industry_bonus = 0.05

                final_score = float(np.clip(raw_score + same_industry_bonus - penalties, 0.0, 0.95))

                if best_valid is None or final_score > best_valid["score"]:
                    best_valid = {
                        "j": j,
                        "score": final_score,
                        "tfidf_score": tfidf_s,
                        "brand_score": brand_s,
                        "penalties": penalties,
                        "reasons": reasons,
                    }

            if cross_prov_hit_for_row:
                cross_prov_count += 1

            # 若无有效高分候选且触发了总/分支机构硬隔离预警，显式记录 BRANCH_ISOLATED
            if branch_blocked_candidate is not None and (
                best_valid is None or best_valid["score"] < self.low_threshold
            ):
                branch_iso_count += 1
                unmatched_count += 1
                blk = branch_blocked_candidate
                cand = EntityMatchCandidate(
                    source_id=lid,
                    target_id=None,
                    match_rule=MatchTier.BRANCH_ISOLATED.value,
                    confidence=0.0,
                    status=MatchStatus.UNMATCHED,
                    evidence={
                        "blocked_right_id": right_ids[blk["j"]],
                        "blocked_right_name": right_raw_names[blk["j"]],
                        "reason": blk["reason"],
                    },
                )
                candidates.append(cand)
                match_rows.append(
                    self._build_match_row(
                        left_id=lid,
                        left_name=lname,
                        left_norm=lp.normalized_name,
                        right_id=None,
                        right_name=None,
                        tier=MatchTier.BRANCH_ISOLATED,
                        status=MatchStatus.UNMATCHED,
                        confidence=0.0,
                        tfidf_score=blk["tfidf_score"],
                        brand_score=blk["brand_score"],
                        conflict_reason=blk["reason"],
                        review_id=None,
                    )
                )
                continue

            if best_valid is not None and best_valid["score"] >= self.high_threshold:
                j = best_valid["j"]
                tier2_count += 1
                cand = EntityMatchCandidate(
                    source_id=lid,
                    target_id=right_ids[j],
                    match_rule=MatchTier.TIER2_PROBABILISTIC.value,
                    confidence=round(best_valid["score"], 4),
                    status=MatchStatus.PROBABILISTIC,
                    evidence={
                        "tfidf_score": round(best_valid["tfidf_score"], 4),
                        "brand_score": round(best_valid["brand_score"], 4),
                        "penalties": round(best_valid["penalties"], 4),
                        "reasons": best_valid["reasons"],
                    },
                )
                candidates.append(cand)
                match_rows.append(
                    self._build_match_row(
                        left_id=lid,
                        left_name=lname,
                        left_norm=lp.normalized_name,
                        right_id=right_ids[j],
                        right_name=right_raw_names[j],
                        tier=MatchTier.TIER2_PROBABILISTIC,
                        status=MatchStatus.PROBABILISTIC,
                        confidence=round(best_valid["score"], 4),
                        tfidf_score=round(best_valid["tfidf_score"], 4),
                        brand_score=round(best_valid["brand_score"], 4),
                        conflict_reason="; ".join(best_valid["reasons"]),
                        review_id=None,
                    )
                )
                continue

            if best_valid is not None and best_valid["score"] >= self.low_threshold:
                j = best_valid["j"]
                tier3_count += 1
                review_seq += 1
                review_id = f"REV_{review_seq:04d}"
                reason_text = "; ".join(best_valid["reasons"]) or "综合得分落入灰区复核区间，建议人工/Agent确认"

                review_item = ReviewQueueItem(
                    review_id=review_id,
                    left_id=lid,
                    left_name=lname,
                    right_id=right_ids[j],
                    right_name=right_raw_names[j],
                    composite_score=round(best_valid["score"], 4),
                    tfidf_score=round(best_valid["tfidf_score"], 4),
                    brand_score=round(best_valid["brand_score"], 4),
                    conflict_reason=reason_text,
                    recommended_action="manual_review",
                )
                review_items.append(review_item)

                cand = EntityMatchCandidate(
                    source_id=lid,
                    target_id=right_ids[j],
                    match_rule=MatchTier.TIER3_REVIEW.value,
                    confidence=round(best_valid["score"], 4),
                    status=MatchStatus.AMBIGUOUS,
                    evidence={
                        "review_id": review_id,
                        "tfidf_score": round(best_valid["tfidf_score"], 4),
                        "brand_score": round(best_valid["brand_score"], 4),
                        "conflict_reason": reason_text,
                    },
                )
                candidates.append(cand)
                match_rows.append(
                    self._build_match_row(
                        left_id=lid,
                        left_name=lname,
                        left_norm=lp.normalized_name,
                        right_id=right_ids[j],
                        right_name=right_raw_names[j],
                        tier=MatchTier.TIER3_REVIEW,
                        status=MatchStatus.AMBIGUOUS,
                        confidence=round(best_valid["score"], 4),
                        tfidf_score=round(best_valid["tfidf_score"], 4),
                        brand_score=round(best_valid["brand_score"], 4),
                        conflict_reason=reason_text,
                        review_id=review_id,
                    )
                )
                continue

            # 未匹配（严禁静默丢弃，完整保留并附带冲突/低分诊断）
            unmatched_count += 1
            low_reason = ""
            best_tfidf = 0.0
            best_brand = 0.0
            best_score = 0.0
            if best_valid is not None:
                best_tfidf = round(best_valid["tfidf_score"], 4)
                best_brand = round(best_valid["brand_score"], 4)
                best_score = round(best_valid["score"], 4)
                low_reason = "; ".join(best_valid["reasons"]) or f"最高候选得分 {best_score:.2f} 低于阈值 {self.low_threshold:.2f}"
            else:
                low_reason = "无满足条件的候选实体"

            cand = EntityMatchCandidate(
                source_id=lid,
                target_id=None,
                match_rule=MatchTier.UNMATCHED.value,
                confidence=best_score,
                status=MatchStatus.UNMATCHED,
                evidence={"reason": low_reason},
            )
            candidates.append(cand)
            match_rows.append(
                self._build_match_row(
                    left_id=lid,
                    left_name=lname,
                    left_norm=lp.normalized_name,
                    right_id=None,
                    right_name=None,
                    tier=MatchTier.UNMATCHED,
                    status=MatchStatus.UNMATCHED,
                    confidence=best_score,
                    tfidf_score=best_tfidf,
                    brand_score=best_brand,
                    conflict_reason=low_reason,
                    review_id=None,
                )
            )

        matches_df = pd.DataFrame(match_rows)
        review_queue_df = (
            pd.DataFrame([item.model_dump() for item in review_items])
            if review_items
            else pd.DataFrame(columns=list(ReviewQueueItem.model_fields.keys()))
        )

        status_breakdown: dict[str, int] = {}
        for c in candidates:
            status_breakdown[c.status.value] = status_breakdown.get(c.status.value, 0) + 1

        events: list[AuditEvent] = [
            AuditEvent(
                event_id=f"{batch_id}_summary",
                module="entity_resolver",
                action="entity_match_completed",
                severity=AuditSeverity.INFO,
                message=(
                    f"完成企业多源实体消歧：左表 {len(left_df)} 条，Tier 1 精确 {tier1_count} 条，"
                    f"Tier 2 高置信 {tier2_count} 条，Tier 3 灰区待复核 {tier3_count} 条，"
                    f"未匹配 {unmatched_count} 条（dropped_rows=0）。"
                ),
                affected_rows=len(left_df),
                details={
                    "tier1_exact": tier1_count,
                    "tier2_high_conf": tier2_count,
                    "tier3_review": tier3_count,
                    "unmatched": unmatched_count,
                },
            )
        ]
        if branch_iso_count > 0:
            events.append(
                AuditEvent(
                    event_id=f"{batch_id}_branch_isolation",
                    module="entity_resolver",
                    action="branch_isolation_guard",
                    severity=AuditSeverity.WARNING,
                    message=f"触发 {branch_iso_count} 次总公司/分支机构硬隔离预警，已阻断错误归并。",
                    affected_rows=branch_iso_count,
                )
            )
        if cross_prov_count > 0:
            events.append(
                AuditEvent(
                    event_id=f"{batch_id}_cross_province",
                    module="entity_resolver",
                    action="cross_province_penalty",
                    severity=AuditSeverity.WARNING,
                    message=f"触发 {cross_prov_count} 次跨省同名企业冲突惩罚，防止异地同名误配。",
                    affected_rows=cross_prov_count,
                )
            )
        if tier3_count > 0:
            events.append(
                AuditEvent(
                    event_id=f"{batch_id}_review_queue",
                    module="entity_resolver",
                    action="review_queue_emitted",
                    severity=AuditSeverity.WARNING,
                    message=f"已输出 {tier3_count} 条灰区样本至 review_queue.csv，等待人工或 Agent 仲裁闭环。",
                    affected_rows=tier3_count,
                )
            )

        audit_report = AuditReport(
            run_id=batch_id,
            module="entity_resolver",
            total_input_rows=len(left_df),
            total_output_rows=len(matches_df),
            unmatched_rows=unmatched_count + tier3_count,
            dropped_rows=0,
            strict_audit_mode=True,
            events=events,
        )

        audit = EntityMatchAudit(
            audit_report=audit_report,
            total_left_records=len(left_df),
            total_right_records=len(right_df),
            tier1_exact_count=tier1_count,
            tier2_high_conf_count=tier2_count,
            tier3_review_count=tier3_count,
            branch_isolation_count=branch_iso_count,
            cross_province_penalty_count=cross_prov_count,
            unmatched_count=unmatched_count,
            high_threshold=self.high_threshold,
            low_threshold=self.low_threshold,
            match_status_breakdown=status_breakdown,
        )

        result = EntityMatchResult(
            matches_df=matches_df,
            review_queue_df=review_queue_df,
            candidates=candidates,
            review_items=review_items,
            audit=audit,
        )

        if ledger is not None and run_id is not None:
            from pathlib import Path as _Path
            from chinaecon_os.core.db import compute_file_sha256 as _sha256
            from chinaecon_os.core.models import DataArtifactRef as _ArtifactRef

            in_arts: list[_ArtifactRef] = []
            out_arts: list[_ArtifactRef] = []
            if left_file is not None and _Path(left_file).exists():
                in_arts.append(
                    _ArtifactRef.from_file(
                        artifact_id="entity_left_table",
                        file_path=left_file,
                        sha256=_sha256(left_file),
                        row_count=len(left_df),
                    )
                )
            if right_file is not None and _Path(right_file).exists():
                in_arts.append(
                    _ArtifactRef.from_file(
                        artifact_id="entity_right_table",
                        file_path=right_file,
                        sha256=_sha256(right_file),
                        row_count=len(right_df),
                    )
                )
            if matches_file is not None and _Path(matches_file).exists():
                out_arts.append(
                    _ArtifactRef.from_file(
                        artifact_id="entity_matches",
                        file_path=matches_file,
                        sha256=_sha256(matches_file),
                        row_count=len(matches_df),
                    )
                )
            if review_queue_file is not None and _Path(review_queue_file).exists():
                out_arts.append(
                    _ArtifactRef.from_file(
                        artifact_id="entity_review_queue",
                        file_path=review_queue_file,
                        sha256=_sha256(review_queue_file),
                        row_count=len(review_queue_df),
                    )
                )

            alerts = [
                {
                    "alert_id": evt.event_id,
                    "severity": evt.severity.value.upper(),
                    "action": evt.action,
                    "message": evt.message,
                    "affected_rows": evt.affected_rows,
                }
                for evt in events
                if evt.severity != AuditSeverity.INFO
            ]
            ledger.record_step(
                run_id=run_id,
                engine="entity_resolver",
                step_name="中文企业多源实体三级消歧与分支隔离",
                input_artifacts=in_arts,
                output_artifacts=out_arts,
                input_rows=len(left_df),
                output_rows=len(matches_df),
                dropped_rows=0,
                parameters={
                    "left_col": left_col,
                    "right_col": right_col,
                    "left_id_col": left_id_col,
                    "right_id_col": right_id_col,
                    "left_uscc_col": left_uscc_col,
                    "right_uscc_col": right_uscc_col,
                    "high_threshold": self.high_threshold,
                    "low_threshold": self.low_threshold,
                    "left_file": str(_Path(left_file).resolve()) if left_file else None,
                    "right_file": str(_Path(right_file).resolve()) if right_file else None,
                    "matches_file": str(_Path(matches_file).resolve()) if matches_file else None,
                    "review_queue_file": str(_Path(review_queue_file).resolve()) if review_queue_file else None,
                },
                audit_metrics={
                    "total_left_records": len(left_df),
                    "total_right_records": len(right_df),
                    "tier1_exact_count": tier1_count,
                    "tier2_high_conf_count": tier2_count,
                    "tier3_review_count": tier3_count,
                    "branch_isolation_count": branch_iso_count,
                    "cross_province_penalty_count": cross_prov_count,
                    "unmatched_rows": unmatched_count,
                    "match_rate": round((tier1_count + tier2_count) / len(left_df), 6) if len(left_df) > 0 else 1.0,
                    "review_preview": [item.model_dump(mode="json") for item in review_items[:10]],
                },
                alerts_summary=alerts,
                parent_step_ids=list(parent_step_ids or ()),
            )

        return result

    @staticmethod
    def _build_match_row(
        *,
        left_id: str,
        left_name: str,
        left_norm: str,
        right_id: str | None,
        right_name: str | None,
        tier: MatchTier,
        status: MatchStatus,
        confidence: float,
        tfidf_score: float,
        brand_score: float,
        conflict_reason: str,
        review_id: str | None,
    ) -> dict[str, Any]:
        """构造统一格式的匹配结果行字典。"""
        return {
            "left_id": left_id,
            "left_name": left_name,
            "left_normalized": left_norm,
            "right_id": right_id,
            "right_name": right_name,
            "match_tier": tier.value,
            "match_status": status.value,
            "confidence": round(confidence, 4),
            "tfidf_score": round(tfidf_score, 4),
            "brand_score": round(brand_score, 4),
            "conflict_reason": conflict_reason,
            "review_id": review_id,
            "reviewer_note": "",
        }


def apply_review_decisions(
    result: EntityMatchResult,
    decisions: pd.DataFrame | str | Path,
) -> EntityMatchResult:
    """将人工或 AI Agent 对 ``review_queue.csv`` 的仲裁结果确定性合入匹配主表。

    支持决策取值：
    - ``approve`` / ``accept`` / ``yes`` / ``true`` / ``1``：确认同一实体，晋升为 ``tier3_approved`` / ``deterministic``；
    - ``reject`` / ``deny`` / ``no`` / ``false`` / ``0``：驳回候选，清空 ``right_id`` 并置为 ``tier3_rejected`` / ``unmatched``（仍保留原行，``dropped_rows == 0``）。
    """
    decisions_df = (
        pd.read_csv(decisions, dtype=str).fillna("")
        if isinstance(decisions, (str, Path))
        else decisions.copy().fillna("")
    )
    required = {"review_id", "decision"}
    if not required.issubset(decisions_df.columns):
        raise ValueError(f"裁决表缺少必要列: {sorted(required - set(decisions_df.columns))}")

    decision_map: dict[str, tuple[str, str]] = {}
    for _, row in decisions_df.iterrows():
        rid = str(row["review_id"]).strip()
        dec = str(row["decision"]).strip().lower()
        note = str(row.get("reviewer_note", "")).strip()
        if rid and dec:
            decision_map[rid] = (dec, note)

    updated_matches = result.matches_df.copy()
    updated_review = result.review_queue_df.copy()
    approved_count = 0
    rejected_count = 0

    approve_tokens = {"approve", "approved", "accept", "yes", "true", "1"}
    reject_tokens = {"reject", "rejected", "deny", "no", "false", "0"}

    for idx, row in updated_matches.iterrows():
        rid = row.get("review_id")
        if pd.isna(rid) or str(rid) not in decision_map:
            continue
        dec, note = decision_map[str(rid)]
        if dec in approve_tokens:
            approved_count += 1
            updated_matches.at[idx, "match_tier"] = MatchTier.TIER3_APPROVED.value
            updated_matches.at[idx, "match_status"] = MatchStatus.DETERMINISTIC.value
            updated_matches.at[idx, "confidence"] = 1.0
            updated_matches.at[idx, "reviewer_note"] = note or "人工/Agent仲裁确认同一实体"
        elif dec in reject_tokens:
            rejected_count += 1
            updated_matches.at[idx, "right_id"] = None
            updated_matches.at[idx, "right_name"] = None
            updated_matches.at[idx, "match_tier"] = MatchTier.TIER3_REJECTED.value
            updated_matches.at[idx, "match_status"] = MatchStatus.UNMATCHED.value
            updated_matches.at[idx, "reviewer_note"] = note or "人工/Agent仲裁驳回"
        else:
            raise ValueError(f"无法识别的裁决值 {dec!r}（review_id={rid}），请使用 approve 或 reject。")

    if not updated_review.empty:
        for idx, row in updated_review.iterrows():
            rid = str(row["review_id"])
            if rid in decision_map:
                dec, note = decision_map[rid]
                updated_review.at[idx, "decision"] = "approve" if dec in approve_tokens else "reject"
                updated_review.at[idx, "reviewer_note"] = note

    # 同步更新审计报告与候选列表，严格维持 dropped_rows == 0
    remaining_review = int((updated_matches["match_tier"] == MatchTier.TIER3_REVIEW.value).sum())
    total_unmatched = int((updated_matches["match_status"] == MatchStatus.UNMATCHED.value).sum())
    status_breakdown = updated_matches["match_status"].value_counts().to_dict()

    new_events = list(result.audit.audit_report.events)
    new_events.append(
        AuditEvent(
            event_id=f"{result.audit.audit_report.run_id}_arbitration",
            module="entity_resolver",
            action="review_decisions_applied",
            severity=AuditSeverity.INFO,
            message=(
                f"已合入人工/Agent 灰区仲裁结论：通过 {approved_count} 条，驳回 {rejected_count} 条，"
                f"剩余待复核 {remaining_review} 条（dropped_rows=0）。"
            ),
            affected_rows=approved_count + rejected_count,
            details={
                "approved": approved_count,
                "rejected": rejected_count,
                "remaining_review": remaining_review,
            },
        )
    )

    updated_audit_report = AuditReport(
        run_id=result.audit.audit_report.run_id,
        module="entity_resolver",
        input_artifacts=result.audit.audit_report.input_artifacts,
        output_artifacts=result.audit.audit_report.output_artifacts,
        total_input_rows=result.audit.total_left_records,
        total_output_rows=len(updated_matches),
        unmatched_rows=total_unmatched + remaining_review,
        dropped_rows=0,
        strict_audit_mode=True,
        events=new_events,
    )

    updated_audit = EntityMatchAudit(
        audit_report=updated_audit_report,
        total_left_records=result.audit.total_left_records,
        total_right_records=result.audit.total_right_records,
        tier1_exact_count=result.audit.tier1_exact_count,
        tier2_high_conf_count=result.audit.tier2_high_conf_count,
        tier3_review_count=remaining_review,
        tier3_approved_count=result.audit.tier3_approved_count + approved_count,
        tier3_rejected_count=result.audit.tier3_rejected_count + rejected_count,
        branch_isolation_count=result.audit.branch_isolation_count,
        cross_province_penalty_count=result.audit.cross_province_penalty_count,
        unmatched_count=total_unmatched,
        high_threshold=result.audit.high_threshold,
        low_threshold=result.audit.low_threshold,
        match_status_breakdown={str(k): int(v) for k, v in status_breakdown.items()},
    )

    updated_candidates: list[EntityMatchCandidate] = []
    for _, row in updated_matches.iterrows():
        updated_candidates.append(
            EntityMatchCandidate(
                source_id=str(row["left_id"]),
                target_id=None if pd.isna(row["right_id"]) or row["right_id"] is None else str(row["right_id"]),
                match_rule=str(row["match_tier"]),
                confidence=float(row["confidence"]),
                status=MatchStatus(str(row["match_status"])),
                evidence={
                    "tfidf_score": float(row["tfidf_score"]),
                    "brand_score": float(row["brand_score"]),
                    "conflict_reason": str(row["conflict_reason"]),
                    "reviewer_note": str(row["reviewer_note"]),
                },
            )
        )

    return EntityMatchResult(
        matches_df=updated_matches,
        review_queue_df=updated_review,
        candidates=updated_candidates,
        review_items=result.review_items,
        audit=updated_audit,
    )
