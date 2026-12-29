"""企业曾用名、简称与统一社会信用代码（USCC）谱系图（``FirmAliasGraph``）。

支持：
1. 加载内置 ``data/seeds/firm_aliases.csv`` 种子库；
2. 一键叠加外部大型工商企业名录或曾用名别名 CSV；
3. 在 Tier 1 确定性匹配阶段基于 USCC 与曾用名谱系进行精准锚定，同时严格拦截分支机构与总公司混同。
"""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Iterable

from chinaecon_os.core.config import get_settings
from chinaecon_os.entity_resolver.models import FirmAliasRecord, NormalizedFirmName
from chinaecon_os.entity_resolver.normalizer import (
    normalize_firm_name,
    normalize_firm_text,
    normalize_uscc,
)


class FirmAliasGraph:
    """中文企业曾用名、简称与 USCC 确定性索引图谱。"""

    def __init__(self, records: Iterable[FirmAliasRecord] = ()) -> None:
        self._records: list[FirmAliasRecord] = []
        self._by_canonical_id: dict[str, FirmAliasRecord] = {}
        self._name_to_canonical_id: dict[str, str] = {}
        self._uscc_to_canonical_id: dict[str, str] = {}
        self.add_records(records)

    @classmethod
    def from_seeds(cls, seeds_dir: str | Path | None = None) -> FirmAliasGraph:
        """从默认或指定种子目录加载 ``firm_aliases.csv``。"""
        base_dir = Path(seeds_dir) if seeds_dir is not None else get_settings().seeds_dir
        assert base_dir is not None
        return cls.from_csv(base_dir / "firm_aliases.csv")

    @classmethod
    def from_csv(
        cls,
        aliases_path: str | Path,
        extra_paths: Iterable[str | Path] | None = None,
    ) -> FirmAliasGraph:
        """从 CSV 加载企业别名谱系，并支持叠加多份外部大型企业别名表。"""
        graph = cls()
        graph.load_aliases_csv(aliases_path)
        if extra_paths:
            for extra in extra_paths:
                graph.load_aliases_csv(extra)
        return graph

    def load_aliases_csv(self, csv_path: str | Path) -> int:
        """加载并校验外部企业曾用名/别名 CSV，返回新增记录数。"""
        path = Path(csv_path)
        if not path.exists():
            raise FileNotFoundError(f"企业别名种子 CSV 不存在: {path}")

        batch: list[FirmAliasRecord] = []
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            for idx, row in enumerate(reader, start=1):
                if not row or not (row.get("canonical_name") or "").strip():
                    continue
                canonical_name = row["canonical_name"].strip()
                alias_name = (row.get("alias_name") or "").strip() or canonical_name
                canonical_id = (row.get("canonical_id") or f"EXT_FIRM_{path.stem}_{idx}").strip()
                uscc = normalize_uscc(row.get("uscc"))
                year_raw = (row.get("effective_year") or "").strip()
                batch.append(
                    FirmAliasRecord(
                        canonical_id=canonical_id,
                        canonical_name=canonical_name,
                        alias_name=alias_name,
                        alias_type=(row.get("alias_type") or "short_name").strip(),
                        uscc=uscc,
                        stock_code=(row.get("stock_code") or "").strip() or None,
                        effective_year=int(year_raw) if year_raw else None,
                        province=(row.get("province") or "").strip() or None,
                        notes=(row.get("notes") or "").strip(),
                    )
                )
        return self.add_records(batch)

    def add_records(self, records: Iterable[FirmAliasRecord]) -> int:
        """批量注册企业曾用名与 USCC 映射索引。"""
        added = 0
        for rec in records:
            self._records.append(rec)
            if rec.canonical_id not in self._by_canonical_id:
                self._by_canonical_id[rec.canonical_id] = rec
            norm_canonical = normalize_firm_text(rec.canonical_name)
            norm_alias = normalize_firm_text(rec.alias_name)
            if norm_canonical:
                self._name_to_canonical_id[norm_canonical] = rec.canonical_id
            if norm_alias:
                self._name_to_canonical_id[norm_alias] = rec.canonical_id
            if rec.uscc:
                self._uscc_to_canonical_id[rec.uscc] = rec.canonical_id
            added += 1
        return added

    @property
    def record_count(self) -> int:
        """已加载别名记录总数。"""
        return len(self._records)

    @property
    def canonical_entity_count(self) -> int:
        """去重后的标准企业实体总数。"""
        return len(self._by_canonical_id)

    def resolve_canonical(
        self,
        name: str | NormalizedFirmName,
        uscc: str | None = None,
    ) -> FirmAliasRecord | None:
        """将企业名或 USCC 映射至标准企业记录。

        注意：若输入经结构化解析被判定为分支机构（``is_branch=True``），
        严禁借用母公司的别名记录进行映射。
        """
        norm_uscc = normalize_uscc(uscc)
        if norm_uscc and norm_uscc in self._uscc_to_canonical_id:
            cid = self._uscc_to_canonical_id[norm_uscc]
            return self._by_canonical_id[cid]

        parsed = name if isinstance(name, NormalizedFirmName) else normalize_firm_name(name)
        if parsed.is_branch:
            # 仅当完整分支机构全称本身被显式录入别名表时才允许命中，绝不向上归并母公司
            cid = self._name_to_canonical_id.get(parsed.normalized_name)
            return self._by_canonical_id[cid] if cid else None

        cid = self._name_to_canonical_id.get(parsed.normalized_name)
        if cid is not None:
            return self._by_canonical_id[cid]
        return None

    def link_by_alias(
        self,
        left_parsed: NormalizedFirmName,
        right_parsed: NormalizedFirmName,
        left_uscc: str | None = None,
        right_uscc: str | None = None,
    ) -> tuple[bool, FirmAliasRecord | None]:
        """判断左右两侧企业是否通过曾用名谱系图指向同一法定主体。"""
        if left_parsed.is_branch != right_parsed.is_branch:
            return False, None
        if left_parsed.is_branch and left_parsed.branch_label != right_parsed.branch_label:
            return False, None

        left_rec = self.resolve_canonical(left_parsed, uscc=left_uscc)
        right_rec = self.resolve_canonical(right_parsed, uscc=right_uscc)
        if left_rec is not None and right_rec is not None and left_rec.canonical_id == right_rec.canonical_id:
            return True, left_rec
        return False, None
