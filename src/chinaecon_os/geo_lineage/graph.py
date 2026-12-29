"""中国历史行政区划时序血缘有向图引擎（``AdcodeLineageGraph``）。

核心能力：
1. 内置 1995–2025 年中国县/市级典型区划变迁种子库，并支持一键加载外部完整历年民政部国标码 CSV 扩展图谱；
2. 支持脏地名消歧（结合年份、省级上下文与简称规范化，多义无法唯一确定时显式返回 ``AMBIGUOUS`` 而不猜测）；
3. 支持前向对齐（如 2000→2020）与后向回溯（如 2020→2000），精准区分 ``1-to-1``、``N-to-1`` 与 ``1-to-N``。
"""

from __future__ import annotations

import csv
import math
import re
from collections import defaultdict
from pathlib import Path
from typing import Iterable

from chinaecon_os.core.config import get_settings
from chinaecon_os.core.models import GeoMappingRecord, MatchStatus
from chinaecon_os.geo_lineage.models import (
    AdcodeCatalogEntry,
    AdcodeTransitionRule,
    CardinalityType,
    ChangeType,
    LineageTraceResult,
    TraceBranch,
    TraceStep,
)

# 行政区划常见尾缀，按长度降序排列用于脏地名归一化
_ADMIN_SUFFIXES: tuple[str, ...] = (
    "彝族自治县",
    "回族自治县",
    "满族自治县",
    "土家族自治县",
    "苗族自治县",
    "壮族自治县",
    "藏族自治县",
    "维吾尔自治区",
    "回族自治区",
    "壮族自治区",
    "自治州",
    "自治县",
    "自治区",
    "特别行政区",
    "林区",
    "新区",
    "地区",
    "省",
    "市",
    "区",
    "县",
    "盟",
    "旗",
)

# 省级简称/全称映射表，用于从“北京市宣武区”“陕西长安县”等脏字符串中提取省份上下文
_PROVINCE_ALIASES: dict[str, tuple[str, ...]] = {
    "11": ("北京市", "北京"),
    "12": ("天津市", "天津"),
    "13": ("河北省", "河北"),
    "14": ("山西省", "山西"),
    "15": ("内蒙古自治区", "内蒙古"),
    "21": ("辽宁省", "辽宁"),
    "22": ("吉林省", "吉林"),
    "23": ("黑龙江省", "黑龙江"),
    "31": ("上海市", "上海"),
    "32": ("江苏省", "江苏"),
    "33": ("浙江省", "浙江"),
    "34": ("安徽省", "安徽"),
    "35": ("福建省", "福建"),
    "36": ("江西省", "江西"),
    "37": ("山东省", "山东"),
    "41": ("河南省", "河南"),
    "42": ("湖北省", "湖北"),
    "43": ("湖南省", "湖南"),
    "44": ("广东省", "广东"),
    "45": ("广西壮族自治区", "广西"),
    "46": ("海南省", "海南"),
    "50": ("重庆市", "重庆"),
    "51": ("四川省", "四川"),
    "52": ("贵州省", "贵州"),
    "53": ("云南省", "云南"),
    "54": ("西藏自治区", "西藏"),
    "61": ("陕西省", "陕西"),
    "62": ("甘肃省", "甘肃"),
    "63": ("青海省", "青海"),
    "64": ("宁夏回族自治区", "宁夏"),
    "65": ("新疆维吾尔自治区", "新疆"),
}

_PROVINCE_PREFIX_PAIRS: list[tuple[str, str]] = sorted(
    [(alias, code) for code, aliases in _PROVINCE_ALIASES.items() for alias in aliases],
    key=lambda item: len(item[0]),
    reverse=True,
)


def _clean_text(raw: str | int) -> str:
    """清理地名或国标码字符串中的空白与标点噪声。"""
    text = str(raw).strip()
    return re.sub(r"[\s\u3000,，、;；·\-—_()（）\[\]【】]+", "", text)


def _strip_admin_suffix(name: str) -> str:
    """剥离末尾行政区划通名，用于简称匹配（仅当剥离后仍有至少 2 个汉字时生效）。"""
    for suffix in _ADMIN_SUFFIXES:
        if name.endswith(suffix) and len(name) - len(suffix) >= 2:
            return name[: -len(suffix)]
    return name


def _normalize_province_filter(province: str | int | None) -> str | None:
    """将省份参数（2 位/6 位代码、全称或简称）统一解析为 2 位省级代码。"""
    if province is None:
        return None
    cleaned = _clean_text(province)
    if not cleaned:
        return None
    if re.fullmatch(r"\d{2}(\d{4})?", cleaned):
        return cleaned[:2]
    for alias, code in _PROVINCE_PREFIX_PAIRS:
        if cleaned == alias:
            return code
    return None


def _extract_province_prefix(cleaned_query: str) -> tuple[str | None, str]:
    """若地名带有省级前缀（如“陕西省长安区”“北京宣武”），拆分出省级代码与区划主体。"""
    for alias, code in _PROVINCE_PREFIX_PAIRS:
        if cleaned_query.startswith(alias) and len(cleaned_query) > len(alias) + 1:
            return code, cleaned_query[len(alias) :]
    return None, cleaned_query


class AdcodeLineageGraph:
    """中国历史行政区划时序血缘有向图。

    内部同时维护：
    - 时序区划目录索引（支持同一 6 位码在不同年份对应不同名称，如 420600 襄樊市→襄阳市）；
    - 按生效年份索引的前向/后向有向变迁边，严格按时间单调推进，避免同码更名/拆分引发环路；
    - 增量加载外部民政部完整历年国标码 CSV 的扩展接口。
    """

    def __init__(
        self,
        catalog_entries: Iterable[AdcodeCatalogEntry] = (),
        transition_rules: Iterable[AdcodeTransitionRule] = (),
    ) -> None:
        self._catalog_by_code: dict[str, list[AdcodeCatalogEntry]] = defaultdict(list)
        self._catalog_all: list[AdcodeCatalogEntry] = []
        self._transitions_by_id: dict[str, AdcodeTransitionRule] = {}
        self._outgoing: dict[str, dict[int, list[AdcodeTransitionRule]]] = defaultdict(
            lambda: defaultdict(list)
        )
        self._incoming: dict[str, dict[int, list[AdcodeTransitionRule]]] = defaultdict(
            lambda: defaultdict(list)
        )

        self.add_catalog_entries(catalog_entries)
        self.add_transition_rules(transition_rules)

    @classmethod
    def from_seeds(cls, seeds_dir: str | Path | None = None) -> AdcodeLineageGraph:
        """从内置或指定种子目录加载默认行政区划目录与变迁图谱。"""
        base_dir = Path(seeds_dir) if seeds_dir is not None else get_settings().seeds_dir
        assert base_dir is not None
        return cls.from_csv(
            catalog_path=base_dir / "adcode_catalog.csv",
            transitions_path=base_dir / "adcode_transitions.csv",
        )

    @classmethod
    def from_csv(
        cls,
        catalog_path: str | Path,
        transitions_path: str | Path,
        extra_catalog_paths: Iterable[str | Path] | None = None,
        extra_transition_paths: Iterable[str | Path] | None = None,
    ) -> AdcodeLineageGraph:
        """从标准 CSV 文件构建血缘图，并支持一键叠加外部历年民政部国标码扩展 CSV。"""
        graph = cls()
        graph.load_catalog_csv(catalog_path)
        if extra_catalog_paths:
            for extra_cat in extra_catalog_paths:
                graph.load_catalog_csv(extra_cat)

        graph.load_transitions_csv(transitions_path)
        if extra_transition_paths:
            for extra_tr in extra_transition_paths:
                graph.load_transitions_csv(extra_tr)
        return graph

    def load_catalog_csv(self, csv_path: str | Path) -> int:
        """加载并校验外部行政区划目录 CSV，返回新增条目数。"""
        path = Path(csv_path)
        if not path.exists():
            raise FileNotFoundError(f"行政区划目录 CSV 不存在: {path}")

        entries: list[AdcodeCatalogEntry] = []
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            for row in reader:
                if not row or not (row.get("adcode") or "").strip():
                    continue
                valid_to_raw = (row.get("valid_to") or "").strip()
                lat_raw = (row.get("lat") or "").strip()
                lon_raw = (row.get("lon") or "").strip()
                adcode = row["adcode"].strip()
                name = row["name"].strip()
                short_name = (row.get("short_name") or "").strip() or _strip_admin_suffix(name)
                province_code = (row.get("province_code") or "").strip() or adcode[:2]
                province_name = (row.get("province_name") or "").strip() or _PROVINCE_ALIASES.get(
                    province_code, (province_code,)
                )[0]
                entries.append(
                    AdcodeCatalogEntry(
                        adcode=adcode,
                        name=name,
                        short_name=short_name,
                        province_code=province_code,
                        province_name=province_name,
                        level=(row.get("level") or "county").strip(),
                        valid_from=int(row["valid_from"].strip()),
                        valid_to=int(valid_to_raw) if valid_to_raw else None,
                        lat=float(lat_raw) if lat_raw else None,
                        lon=float(lon_raw) if lon_raw else None,
                        notes=(row.get("notes") or "").strip(),
                    )
                )
        return self.add_catalog_entries(entries)

    def load_transitions_csv(self, csv_path: str | Path) -> int:
        """加载并校验外部行政区划变迁规则 CSV，返回新增规则数。"""
        path = Path(csv_path)
        if not path.exists():
            raise FileNotFoundError(f"行政区划变迁规则 CSV 不存在: {path}")

        rules: list[AdcodeTransitionRule] = []
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            for idx, row in enumerate(reader, start=1):
                if not row or not (row.get("from_code") or "").strip():
                    continue
                weight_raw = (row.get("weight") or "1.0").strip()
                rules.append(
                    AdcodeTransitionRule(
                        transition_id=(row.get("transition_id") or f"EXT_{path.stem}_{idx}").strip(),
                        from_code=row["from_code"].strip(),
                        from_name=row["from_name"].strip(),
                        to_code=row["to_code"].strip(),
                        to_name=row["to_name"].strip(),
                        effective_year=int(row["effective_year"].strip()),
                        change_type=ChangeType(row["change_type"].strip().upper()),
                        weight=float(weight_raw) if weight_raw else 1.0,
                        source_doc=(row.get("source_doc") or "").strip(),
                        notes=(row.get("notes") or "").strip(),
                    )
                )
        return self.add_transition_rules(rules)

    def add_catalog_entries(self, entries: Iterable[AdcodeCatalogEntry]) -> int:
        """向图谱追加目录条目并保持按生效年份有序。"""
        added = 0
        for entry in entries:
            existing = self._catalog_by_code[entry.adcode]
            dup = any(
                e.name == entry.name and e.valid_from == entry.valid_from and e.valid_to == entry.valid_to
                for e in existing
            )
            if dup:
                continue
            existing.append(entry)
            existing.sort(key=lambda item: item.valid_from)
            self._catalog_all.append(entry)
            added += 1
        return added

    def add_transition_rules(self, rules: Iterable[AdcodeTransitionRule]) -> int:
        """向图谱追加变迁规则，并对 ``SPLIT`` 分组权重和进行严格校验。"""
        added = 0
        affected_split_groups: set[tuple[str, int]] = set()
        for rule in rules:
            if rule.transition_id in self._transitions_by_id:
                continue
            self._transitions_by_id[rule.transition_id] = rule
            self._outgoing[rule.from_code][rule.effective_year].append(rule)
            self._incoming[rule.to_code][rule.effective_year].append(rule)
            if rule.change_type == ChangeType.SPLIT:
                affected_split_groups.add((rule.from_code, rule.effective_year))
            added += 1

        for from_code, year in affected_split_groups:
            split_rules = [
                r
                for r in self._outgoing[from_code][year]
                if r.change_type == ChangeType.SPLIT
            ]
            total_weight = sum(r.weight for r in split_rules)
            if not math.isclose(total_weight, 1.0, rel_tol=1e-6, abs_tol=1e-6):
                raise ValueError(
                    f"违反一拆多权重守恒约束：区划 {from_code} 在 {year} 年的 SPLIT 权重和为 "
                    f"{total_weight:.6f}，必须严格等于 1.0。"
                )
        return added

    @property
    def catalog_count(self) -> int:
        """目录记录总数。"""
        return len(self._catalog_all)

    @property
    def transition_count(self) -> int:
        """变迁规则总数。"""
        return len(self._transitions_by_id)

    @property
    def transitions(self) -> list[AdcodeTransitionRule]:
        """返回按生效年份与规则 ID 排序的全部变迁规则列表。"""
        return sorted(
            self._transitions_by_id.values(),
            key=lambda r: (r.effective_year, r.transition_id),
        )

    def get_entry_at_year(self, adcode: str, year: int) -> AdcodeCatalogEntry | None:
        """查询指定国标码在给定年份对应的目录版本（若年份略越界则返回最近历史版本）。"""
        entries = self._catalog_by_code.get(adcode)
        if not entries:
            return None
        for entry in entries:
            if entry.is_active_in(year):
                return entry
        # 边界年份容错：例如变更发生当年查询旧条目，或历史早期查询最早条目
        for entry in entries:
            if entry.valid_to == year:
                return entry
        earlier = [e for e in entries if e.valid_from <= year]
        if earlier:
            return earlier[-1]
        return entries[0]

    def get_name_at_year(self, adcode: str, year: int, fallback: str | None = None) -> str:
        """返回指定国标码在给定年份的规范中文名称。"""
        entry = self.get_entry_at_year(adcode, year)
        if entry is not None:
            return entry.name
        return fallback or adcode

    def _existed_strictly_before(self, adcode: str, year: int) -> bool:
        """判断某国标码在指定年份之前是否已存在（用于区分吸收式合并与新设式合并）。"""
        entries = self._catalog_by_code.get(adcode)
        if not entries:
            return False
        earliest_from = min(e.valid_from for e in entries)
        return earliest_from < year

    def resolve_region(
        self,
        query: str | int,
        year: int,
        province: str | int | None = None,
    ) -> tuple[AdcodeCatalogEntry | None, MatchStatus, str]:
        """解析国标码或脏地名，并结合年份与省份上下文完成消歧。

        Returns:
            ``(matched_entry, match_status, disambiguation_note)``
        """
        cleaned = _clean_text(query)
        if not cleaned:
            return None, MatchStatus.UNMATCHED, "输入区划标识为空"

        explicit_prov = _normalize_province_filter(province)
        if province is not None and explicit_prov is None:
            return None, MatchStatus.UNMATCHED, f"无法识别的省份筛选条件: {province!r}"

        # 1. 6 位标准国标码直接匹配
        if re.fullmatch(r"\d{6}", cleaned):
            entry = self.get_entry_at_year(cleaned, year)
            if entry is None:
                return None, MatchStatus.UNMATCHED, f"目录中未收录国标码 {cleaned}"
            if explicit_prov and entry.province_code != explicit_prov:
                return (
                    None,
                    MatchStatus.UNMATCHED,
                    f"国标码 {cleaned} 属于 {entry.province_name}，与指定省份不符",
                )
            return entry, MatchStatus.EXACT, f"国标码精确匹配: {entry.adcode} ({entry.name})"

        # 2. 脏地名解析：尝试剥离前缀省份名
        inferred_prov, core_name = _extract_province_prefix(cleaned)
        prov_code = explicit_prov or inferred_prov
        stripped_core = _strip_admin_suffix(core_name)

        def _filter_by_province(items: list[AdcodeCatalogEntry]) -> list[AdcodeCatalogEntry]:
            if prov_code is None:
                return items
            return [e for e in items if e.province_code == prov_code]

        # 优先级 1：全称精确匹配；优先级 2：简称或去后缀归一化匹配
        exact_matches = _filter_by_province([e for e in self._catalog_all if e.name == core_name])
        fuzzy_matches = _filter_by_province(
            [
                e
                for e in self._catalog_all
                if e.short_name == core_name
                or e.short_name == stripped_core
                or _strip_admin_suffix(e.name) == stripped_core
            ]
        )

        candidates = exact_matches if exact_matches else fuzzy_matches
        match_kind = "全称匹配" if exact_matches else "脏地名简称/去后缀归一化匹配"

        if not candidates:
            return None, MatchStatus.UNMATCHED, f"未在目录中找到与 {query!r} 匹配的行政区划"

        # 3. 结合年份窗口消歧（先严格存续期，再含边界年，最后按最近生效期收窄）
        active_strict = [e for e in candidates if e.is_active_in(year)]
        if active_strict:
            narrowed = active_strict
        else:
            active_boundary = [
                e for e in candidates if e.valid_from <= year and (e.valid_to is None or year <= e.valid_to)
            ]
            narrowed = active_boundary if active_boundary else candidates

        # 按 adcode 去重（保留最贴合年份的版本）
        by_code: dict[str, AdcodeCatalogEntry] = {}
        for item in narrowed:
            if item.adcode not in by_code or item.is_active_in(year):
                by_code[item.adcode] = item

        # 若同时存在精确全称与模糊候选且同一省份年份唯一，则收窄结果
        if len(by_code) == 1:
            resolved = next(iter(by_code.values()))
            status = MatchStatus.EXACT if exact_matches and not inferred_prov else MatchStatus.DETERMINISTIC
            note = (
                f"{match_kind}成功: {query!r} ({year}年) -> "
                f"{resolved.adcode} {resolved.province_name}{resolved.name}"
            )
            return resolved, status, note

        # 多地同名无法仅凭年份唯一消歧（例如 2020 年“长安区”同时存在于河北石家庄与陕西西安）
        choices = ", ".join(
            f"{e.adcode}({e.province_name}{e.name}, {e.valid_from}-{e.valid_to or '今'})"
            for e in sorted(by_code.values(), key=lambda x: x.adcode)
        )
        return (
            None,
            MatchStatus.AMBIGUOUS,
            f"地名 {query!r} 在 {year} 年存在多地同名歧义，请补充 province 上下文；候选: {choices}",
        )

    def trace(
        self,
        code_or_name: str | int,
        source_year: int,
        target_year: int,
        province: str | int | None = None,
    ) -> LineageTraceResult:
        """追踪指定行政区划从 ``source_year`` 到 ``target_year`` 的完整时空血缘路径。

        同时支持前向对齐（``source_year < target_year``）与后向回溯（``source_year > target_year``）。
        """
        direction = (
            "same_year"
            if source_year == target_year
            else ("forward" if source_year < target_year else "backward")
        )
        source_entry, resolve_status, note = self.resolve_region(
            query=code_or_name,
            year=source_year,
            province=province,
        )

        if source_entry is None:
            raw_code = _clean_text(code_or_name)
            placeholder_code = raw_code if re.fullmatch(r"\d{6}", raw_code) else "000000"
            return LineageTraceResult(
                query=str(code_or_name),
                resolved_source_code=None,
                resolved_source_name=None,
                resolved_province=None,
                source_year=source_year,
                target_year=target_year,
                direction=direction,
                cardinality=CardinalityType.UNMATCHED,
                status=resolve_status,
                branches=[],
                geo_records=[
                    GeoMappingRecord(
                        source_code=placeholder_code,
                        source_year=source_year,
                        target_year=target_year,
                        target_code=None,
                        weight=0.0,
                        lineage_type="unmatched",
                        status=resolve_status,
                    )
                ],
                disambiguation_note=note,
            )

        if direction == "same_year":
            branch = TraceBranch(
                target_code=source_entry.adcode,
                target_name=source_entry.name,
                cumulative_weight=1.0,
                steps=[],
                change_types=[ChangeType.UNCHANGED],
                cardinality=CardinalityType.ONE_TO_ONE,
                status=resolve_status,
                is_ambiguous_split=False,
            )
            return self._finalize_trace_result(
                query=str(code_or_name),
                source_entry=source_entry,
                source_year=source_year,
                target_year=target_year,
                direction=direction,
                branches=[branch],
                resolve_status=resolve_status,
                disambiguation_note=note,
            )

        if direction == "forward":
            raw_branches = self._trace_forward(
                start_code=source_entry.adcode,
                start_name=source_entry.name,
                source_year=source_year,
                target_year=target_year,
            )
        else:
            raw_branches = self._trace_backward(
                start_code=source_entry.adcode,
                start_name=source_entry.name,
                source_year=source_year,
                target_year=target_year,
            )

        return self._finalize_trace_result(
            query=str(code_or_name),
            source_entry=source_entry,
            source_year=source_year,
            target_year=target_year,
            direction=direction,
            branches=raw_branches,
            resolve_status=resolve_status,
            disambiguation_note=note,
        )

    def _trace_forward(
        self,
        start_code: str,
        start_name: str,
        source_year: int,
        target_year: int,
    ) -> list[TraceBranch]:
        """前向时序血缘追踪（时间严格单调递增，天然规避同码更名/拆分环路）。"""
        terminal_branches: list[TraceBranch] = []

        def _dfs(
            cur_code: str,
            cur_name: str,
            cur_year: int,
            cum_weight: float,
            steps: list[TraceStep],
        ) -> None:
            candidate_years = sorted(
                y for y in self._outgoing.get(cur_code, {}) if cur_year < y <= target_year
            )
            if not candidate_years:
                target_name = self.get_name_at_year(cur_code, target_year, fallback=cur_name)
                change_types = [s.change_type for s in steps] or [ChangeType.UNCHANGED]
                has_split = any(ct == ChangeType.SPLIT for ct in change_types)
                has_merge = any(ct == ChangeType.MERGE for ct in change_types)
                if has_split:
                    card = CardinalityType.ONE_TO_MANY
                elif has_merge:
                    card = CardinalityType.MANY_TO_ONE
                else:
                    card = CardinalityType.ONE_TO_ONE

                terminal_branches.append(
                    TraceBranch(
                        target_code=cur_code,
                        target_name=target_name,
                        cumulative_weight=round(cum_weight, 8),
                        steps=list(steps),
                        change_types=change_types,
                        cardinality=card,
                        status=MatchStatus.AMBIGUOUS if has_split else MatchStatus.DETERMINISTIC,
                        is_ambiguous_split=has_split,
                    )
                )
                return

            next_year = candidate_years[0]
            rules = self._outgoing[cur_code][next_year]
            for rule in rules:
                step = TraceStep(
                    transition_id=rule.transition_id,
                    effective_year=rule.effective_year,
                    from_code=rule.from_code,
                    from_name=rule.from_name,
                    to_code=rule.to_code,
                    to_name=rule.to_name,
                    change_type=rule.change_type,
                    weight=rule.weight,
                    direction="forward",
                    source_doc=rule.source_doc,
                    notes=rule.notes,
                )
                _dfs(
                    cur_code=rule.to_code,
                    cur_name=rule.to_name,
                    cur_year=next_year,
                    cum_weight=cum_weight * rule.weight,
                    steps=[*steps, step],
                )

        _dfs(start_code, start_name, source_year, 1.0, [])
        return terminal_branches

    def _trace_backward(
        self,
        start_code: str,
        start_name: str,
        source_year: int,
        target_year: int,
    ) -> list[TraceBranch]:
        """后向历史血缘回溯（时间严格单调递减，兼容吸收式合并与新设式合并）。"""
        terminal_branches: list[TraceBranch] = []

        def _dfs(
            cur_code: str,
            cur_name: str,
            cur_year: int,
            cum_weight: float,
            steps: list[TraceStep],
        ) -> None:
            candidate_years = sorted(
                (y for y in self._incoming.get(cur_code, {}) if target_year < y <= cur_year),
                reverse=True,
            )
            if not candidate_years:
                target_name = self.get_name_at_year(cur_code, target_year, fallback=cur_name)
                change_types = [s.change_type for s in steps] or [ChangeType.UNCHANGED]
                has_split = any(ct == ChangeType.SPLIT for ct in change_types)
                has_merge = any(ct == ChangeType.MERGE for ct in change_types)
                if has_merge:
                    card = CardinalityType.MANY_TO_ONE
                elif has_split:
                    card = CardinalityType.ONE_TO_MANY
                else:
                    card = CardinalityType.ONE_TO_ONE

                terminal_branches.append(
                    TraceBranch(
                        target_code=cur_code,
                        target_name=target_name,
                        cumulative_weight=round(cum_weight, 8),
                        steps=list(steps),
                        change_types=change_types,
                        cardinality=card,
                        status=MatchStatus.DETERMINISTIC,
                        is_ambiguous_split=has_split,
                    )
                )
                return

            prev_year = candidate_years[0]
            incoming_rules = self._incoming[cur_code][prev_year]

            # 若当前区划在 prev_year 之前已独立存在且本年仅吸收了外部并入/拆入区划，
            # 则后向回溯既包含自身延续分支，也包含被吸收的历史前驱分支。
            has_self_rule = any(r.from_code == cur_code for r in incoming_rules)
            is_absorptive = (
                not has_self_rule
                and self._existed_strictly_before(cur_code, prev_year)
                and all(r.change_type in {ChangeType.MERGE, ChangeType.SPLIT} for r in incoming_rules)
            )
            if is_absorptive:
                _dfs(
                    cur_code=cur_code,
                    cur_name=self.get_name_at_year(cur_code, prev_year - 1, fallback=cur_name),
                    cur_year=prev_year - 1,
                    cum_weight=cum_weight,
                    steps=steps,
                )

            for rule in incoming_rules:
                step = TraceStep(
                    transition_id=rule.transition_id,
                    effective_year=rule.effective_year,
                    from_code=rule.to_code,
                    from_name=rule.to_name,
                    to_code=rule.from_code,
                    to_name=rule.from_name,
                    change_type=rule.change_type,
                    weight=rule.weight,
                    direction="backward",
                    source_doc=rule.source_doc,
                    notes=rule.notes,
                )
                _dfs(
                    cur_code=rule.from_code,
                    cur_name=rule.from_name,
                    cur_year=prev_year - 1,
                    cum_weight=cum_weight * rule.weight,
                    steps=[*steps, step],
                )

        _dfs(start_code, start_name, source_year, 1.0, [])
        return terminal_branches

    def _finalize_trace_result(
        self,
        query: str,
        source_entry: AdcodeCatalogEntry,
        source_year: int,
        target_year: int,
        direction: str,
        branches: list[TraceBranch],
        resolve_status: MatchStatus,
        disambiguation_note: str,
    ) -> LineageTraceResult:
        """汇总分支基数、状态并构造兼容冻结契约的 ``GeoMappingRecord`` 列表。"""
        has_split = any(b.is_ambiguous_split for b in branches)
        has_merge = any(ChangeType.MERGE in b.change_types for b in branches)
        has_any_change = any(len(b.steps) > 0 for b in branches)

        if len(branches) > 1:
            if direction == "forward":
                overall_cardinality = CardinalityType.ONE_TO_MANY
                overall_status = MatchStatus.AMBIGUOUS if has_split else MatchStatus.DETERMINISTIC
                for b in branches:
                    b.cardinality = CardinalityType.ONE_TO_MANY
                    if has_split:
                        b.is_ambiguous_split = True
                        b.status = MatchStatus.AMBIGUOUS
            else:
                # 后向回溯出现多前驱（例如西城区 2020→2000 回溯到西城区 + 宣武区）
                overall_cardinality = CardinalityType.MANY_TO_ONE
                overall_status = MatchStatus.DETERMINISTIC
                for b in branches:
                    b.cardinality = CardinalityType.MANY_TO_ONE
        elif has_split:
            overall_cardinality = CardinalityType.ONE_TO_MANY
            overall_status = MatchStatus.AMBIGUOUS
        elif has_merge:
            overall_cardinality = CardinalityType.MANY_TO_ONE
            overall_status = MatchStatus.DETERMINISTIC
        else:
            overall_cardinality = CardinalityType.ONE_TO_ONE
            if not has_any_change and resolve_status == MatchStatus.EXACT:
                overall_status = MatchStatus.EXACT
                branches[0].status = MatchStatus.EXACT
            else:
                overall_status = MatchStatus.DETERMINISTIC
                branches[0].status = MatchStatus.DETERMINISTIC

        geo_records: list[GeoMappingRecord] = []
        for b in branches:
            lineage_label = (
                "unchanged"
                if not b.steps
                else "->".join(ct.value.lower() for ct in b.change_types)
            )
            geo_records.append(
                GeoMappingRecord(
                    source_code=source_entry.adcode,
                    source_year=source_year,
                    target_year=target_year,
                    target_code=b.target_code,
                    weight=min(max(b.cumulative_weight, 0.0), 1.0),
                    lineage_type=lineage_label,
                    status=b.status,
                )
            )

        return LineageTraceResult(
            query=query,
            resolved_source_code=source_entry.adcode,
            resolved_source_name=source_entry.name,
            resolved_province=source_entry.province_name,
            source_year=source_year,
            target_year=target_year,
            direction=direction,
            cardinality=overall_cardinality,
            status=overall_status,
            branches=branches,
            geo_records=geo_records,
            disambiguation_note=disambiguation_note,
        )
