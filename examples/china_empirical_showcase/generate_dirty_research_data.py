#!/usr/bin/env python3
"""生成 Phase 6 综合实证大案例多源脏数据集。

模拟课题：《区域政策、企业绿色创新与家庭福利——多源脏数据全链路治理》

生成内容（全部确定性可复现，写入 ``raw_data/``）：
1. **县域宏观政策面板（2005–2022）** ``county_policy_panel.csv`` 与坐标表 ``county_coords_2022.csv``：
   涵盖安徽巢湖市 2011 一拆多、北京宣武/崇文 2010 合并至西城/东城、西安长安县 2002 撤县设区、
   四川简阳市 2016 由资阳划转成都、山东莱芜 2019 并入济南、湖北襄樊 2010 更名襄阳，
   以及“西安长安区 vs 石家庄长安区”跨省同名消歧与 1 条无省份上下文多义样本（检验零静默丢弃）。
2. **上市公司与绿色专利企业匹配表** ``listed_green_patents.csv`` 与 ``csmar_firms_reference.csv``：
   涵盖曾用名（青岛海尔 → 海尔智家）、全角括号归一化（宁德时代（中国） ↔ 宁德时代(中国)）、
   USCC 精确锚定（隆基股份 → 隆基绿能）、Tier 2 高置信匹配、总公司 vs 分公司硬隔离、
   跨省同名惩罚拦截，以及进入灰区复核队列后由人工/Agent 裁决闭环的样本。
3. **两期中国微观家庭福利调研 Stata ``.dta``（2018 & 2022）** 及两套 YAML 规范：
   ``household_welfare_2018.dta``（300 户）与 ``household_welfare_2022.dta``（300 户，260 户追踪平衡），
   在 2022 年植入三大典型陷阱（万元/元单位突变 10000x、满意度量表 1–5 方向反转、消费支出残余 ``-8/-9``），
   并配套 ``spec_raw_traps.yaml``（原始诊断）与 ``spec_fixed.yaml``（探针归零修复版）。
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

SHOWCASE_DIR = Path(__file__).resolve().parent
RAW_DATA_DIR = SHOWCASE_DIR / "raw_data"


def _generate_county_panel_and_coords(raw_dir: Path) -> tuple[Path, Path]:
    """生成 2005–2022 县域政策面板与 2022 基准区划经纬度坐标表。"""
    rows: list[dict[str, object]] = [
        # 1. 安徽巢湖市：2011 年一拆多至合肥(0.45)/芜湖(0.30)/马鞍山(0.25)
        {"region": "巢湖市", "province": "安徽省", "year": 2005, "gdp_billion": 360.0, "green_policy_fund": 12.0},
        {"region": "巢湖市", "province": "安徽省", "year": 2010, "gdp_billion": 620.0, "green_policy_fund": 24.0},
        {"region": "合肥市", "province": "安徽省", "year": 2015, "gdp_billion": 5660.0, "green_policy_fund": 185.0},
        {"region": "合肥市", "province": "安徽省", "year": 2022, "gdp_billion": 12013.0, "green_policy_fund": 420.0},
        # 2. 北京宣武区+西城区、崇文区+东城区：2010 年多合一合并
        {"region": "宣武区", "province": "北京市", "year": 2005, "gdp_billion": 285.0, "green_policy_fund": 9.5},
        {"region": "西城区", "province": "北京市", "year": 2005, "gdp_billion": 915.0, "green_policy_fund": 28.5},
        {"region": "崇文区", "province": "北京市", "year": 2005, "gdp_billion": 195.0, "green_policy_fund": 6.0},
        {"region": "东城区", "province": "北京市", "year": 2005, "gdp_billion": 640.0, "green_policy_fund": 21.0},
        {"region": "西城区", "province": "北京市", "year": 2020, "gdp_billion": 5061.0, "green_policy_fund": 165.0},
        {"region": "东城区", "province": "北京市", "year": 2020, "gdp_billion": 2956.0, "green_policy_fund": 102.0},
        # 3. 西安长安县撤县设区 + 石家庄长安区跨省同名消歧
        {"region": "长安县", "province": "陕西省", "year": 2000, "gdp_billion": 78.0, "green_policy_fund": 3.2},
        {"region": "长安区", "province": "陕西省", "year": 2010, "gdp_billion": 345.0, "green_policy_fund": 14.5},
        {"region": "长安区", "province": "陕西省", "year": 2022, "gdp_billion": 1320.0, "green_policy_fund": 58.0},
        {"region": "长安区", "province": "河北省", "year": 2010, "gdp_billion": 410.0, "green_policy_fund": 16.0},
        {"region": "长安区", "province": "河北省", "year": 2022, "gdp_billion": 980.0, "green_policy_fund": 44.0},
        # 4. 四川简阳市：2016 年由资阳市(512081)划转成都市代管(510185)
        {"region": "512081", "province": "四川省", "year": 2010, "gdp_billion": 265.0, "green_policy_fund": 8.0},
        {"region": "简阳市", "province": "四川省", "year": 2015, "gdp_billion": 412.0, "green_policy_fund": 18.0},
        {"region": "简阳市", "province": "四川省", "year": 2022, "gdp_billion": 648.0, "green_policy_fund": 35.0},
        # 5. 山东莱芜市：2019 年并入济南市；湖北襄樊市：2010 年更名襄阳市
        {"region": "莱芜市", "province": "山东省", "year": 2015, "gdp_billion": 690.0, "green_policy_fund": 22.0},
        {"region": "济南市", "province": "山东省", "year": 2015, "gdp_billion": 6100.0, "green_policy_fund": 210.0},
        {"region": "襄樊市", "province": "湖北省", "year": 2005, "gdp_billion": 615.0, "green_policy_fund": 17.5},
        {"region": "襄阳市", "province": "湖北省", "year": 2022, "gdp_billion": 5827.0, "green_policy_fund": 195.0},
        # 6. 故意保留 1 条缺省份上下文的同名“长安区”用于演示 AMBIGUOUS 零静默丢弃保护
        {"region": "长安区", "province": "", "year": 2015, "gdp_billion": 520.0, "green_policy_fund": 20.0},
    ]
    panel_path = raw_dir / "county_policy_panel.csv"
    pd.DataFrame(rows).to_csv(panel_path, index=False, encoding="utf-8-sig")

    coords_rows = [
        {"adcode": "110101", "name": "东城区", "lat": 39.9289, "lon": 116.4164},
        {"adcode": "110102", "name": "西城区", "lat": 39.9123, "lon": 116.3659},
        {"adcode": "130102", "name": "长安区(石家庄)", "lat": 38.0484, "lon": 114.5390},
        {"adcode": "340100", "name": "合肥市", "lat": 31.8206, "lon": 117.2272},
        {"adcode": "340200", "name": "芜湖市", "lat": 31.3529, "lon": 118.4329},
        {"adcode": "340500", "name": "马鞍山市", "lat": 31.6705, "lon": 118.5068},
        {"adcode": "370100", "name": "济南市", "lat": 36.6512, "lon": 117.1201},
        {"adcode": "420600", "name": "襄阳市", "lat": 32.0090, "lon": 112.1224},
        {"adcode": "510185", "name": "简阳市", "lat": 30.3910, "lon": 104.5472},
        {"adcode": "610116", "name": "长安区(西安)", "lat": 34.1571, "lon": 108.9416},
    ]
    coords_path = raw_dir / "county_coords_2022.csv"
    pd.DataFrame(coords_rows).to_csv(coords_path, index=False, encoding="utf-8-sig")
    return panel_path, coords_path


def _generate_firm_datasets(raw_dir: Path) -> tuple[Path, Path]:
    """生成上市公司与绿色专利企业脏名匹配左右双表。"""
    left_rows = [
        # Tier 1: 曾用名谱系命中（青岛海尔 -> 海尔智家）
        {"patent_applicant_id": "P01", "firm_name": "青岛海尔股份有限公司", "uscc": "", "green_patents_2022": 186},
        # Tier 1: 全角括号与全角空白确定性归一化精确命中
        {"patent_applicant_id": "P02", "firm_name": "　宁德时代（中国）新能源科技股份有限公司　", "uscc": "", "green_patents_2022": 512},
        # Tier 1: 18 位 USCC 精确锚定 + 证券简称（隆基股份 -> 隆基绿能）
        {"patent_applicant_id": "P03", "firm_name": "隆基股份", "uscc": "916101327197551292", "green_patents_2022": 294},
        # Tier 1: 简称命中（贵州茅台 -> 贵州茅台酒股份有限公司）
        {"patent_applicant_id": "P04", "firm_name": "贵州茅台", "uscc": "", "green_patents_2022": 37},
        # Tier 2: 高置信混合打分（组织形式与原子行业词差异）
        {"patent_applicant_id": "P05", "firm_name": "苏州星河智能装备有限公司", "uscc": "", "green_patents_2022": 64},
        # Tier 3 灰区样本 1：后续通过 apply_review_decisions -> approve 闭环
        {"patent_applicant_id": "P06", "firm_name": "杭州云帆数据科技有限公司", "uscc": "", "green_patents_2022": 29},
        # Tier 3 灰区样本 2：同城同字号但行业迥异 -> reject 闭环
        {"patent_applicant_id": "P07", "firm_name": "宁波海蓝智能科技有限公司", "uscc": "", "green_patents_2022": 15},
        # 硬红线 1：总公司 vs 分公司绝对硬隔离
        {"patent_applicant_id": "P08", "firm_name": "中国银行股份有限公司北京分行", "uscc": "", "green_patents_2022": 11},
        # 硬红线 2：跨省同名无关联企业显著惩罚拦截
        {"patent_applicant_id": "P09", "firm_name": "陕西宏达科技有限公司", "uscc": "", "green_patents_2022": 9},
    ]

    right_rows = [
        {"stkcd": "600690", "target_name": "海尔智家股份有限公司", "uscc": "91370200264574251E"},
        {"stkcd": "300750", "target_name": "宁德时代(中国)新能源科技股份有限公司", "uscc": "91350900587527783P"},
        {"stkcd": "601012", "target_name": "隆基绿能科技股份有限公司", "uscc": "916101327197551292"},
        {"stkcd": "600519", "target_name": "贵州茅台酒股份有限公司", "uscc": "9152000071430580XT"},
        {"stkcd": "688901", "target_name": "苏州星河智能装备科技股份有限公司", "uscc": ""},
        {"stkcd": "301902", "target_name": "杭州云帆信息服务有限公司", "uscc": ""},
        {"stkcd": "301903", "target_name": "宁波海蓝电子商贸有限公司", "uscc": ""},
        {"stkcd": "601988", "target_name": "中国银行股份有限公司", "uscc": "911000001000013428"},
        {"stkcd": "002999", "target_name": "广东宏达科技有限公司", "uscc": ""},
    ]

    left_path = raw_dir / "listed_green_patents.csv"
    right_path = raw_dir / "csmar_firms_reference.csv"
    pd.DataFrame(left_rows).to_csv(left_path, index=False, encoding="utf-8-sig")
    pd.DataFrame(right_rows).to_csv(right_path, index=False, encoding="utf-8-sig")
    return left_path, right_path


def _generate_household_dta_and_specs(raw_dir: Path) -> tuple[Path, Path, Path, Path]:
    """生成 2018 & 2022 两期家庭福利调研 Stata .dta 文件及陷阱/修复 YAML 规范。"""
    rng = np.random.default_rng(20261230)
    n_wave = 300
    prov_choices = [11, 13, 34, 37, 42, 51, 61]
    sat_probs_forward = [0.04, 0.08, 0.20, 0.43, 0.25]

    # Wave 2018 (300 户)
    hhid_18 = [f"HH_{i:04d}" for i in range(1, n_wave + 1)]
    prov_18 = rng.choice(prov_choices, size=n_wave).astype(np.int32)
    inc_18 = np.round(rng.lognormal(mean=np.log(62000.0), sigma=0.40, size=n_wave), 2)
    sat_18 = rng.choice([1, 2, 3, 4, 5], size=n_wave, p=sat_probs_forward).astype(np.int32)
    exp_18 = np.round(rng.lognormal(mean=np.log(35000.0), sigma=0.35, size=n_wave)).astype(np.int32)
    hsize_18 = rng.choice([1, 2, 3, 4, 5, 6], size=n_wave, p=[0.08, 0.24, 0.32, 0.22, 0.10, 0.04]).astype(np.int32)

    dta_18 = raw_dir / "household_welfare_2018.dta"
    pd.DataFrame(
        {
            "hhid": hhid_18,
            "prov_code": prov_18,
            "fincome18": inc_18,
            "q_welfare18": sat_18,
            "fexp18": exp_18,
            "hsize18": hsize_18,
        }
    ).to_stata(
        dta_18,
        write_index=False,
        version=118,
        variable_labels={
            "hhid": "家庭唯一识别码",
            "prov_code": "省级行政区划代码",
            "fincome18": "2018年家庭可支配年收入（单位：元）",
            "q_welfare18": "2018年家庭福利满意度（1=非常不满意，5=非常满意）",
            "fexp18": "2018年家庭年消费支出（单位：元）",
            "hsize18": "2018年家庭常住人口数（人）",
        },
        value_labels={
            "q_welfare18": {
                1: "非常不满意",
                2: "不太满意",
                3: "一般",
                4: "比较满意",
                5: "非常满意",
            }
        },
    )

    # Wave 2022 (260 户追踪 + 40 户新增)，植入三大实证陷阱
    hhid_22 = [f"HH_{i:04d}" for i in range(1, 261)] + [f"HH_{i:04d}" for i in range(301, 341)]
    prov_22 = np.concatenate([prov_18[:260], rng.choice(prov_choices, size=40).astype(np.int32)])
    # 陷阱 1：收入口径由元变为万元 (10000x)
    inc_22_wanyuan = np.round(rng.lognormal(mean=np.log(64500.0), sigma=0.40, size=n_wave) / 10000.0, 4)
    # 陷阱 2：满意度 1-5 量表方向反转
    sat_22_rev = (6 - rng.choice([1, 2, 3, 4, 5], size=n_wave, p=sat_probs_forward)).astype(np.int32)
    # 陷阱 3：消费支出混入 -8(跳答) 与 -9(拒答) 共 38 条
    exp_22 = np.round(rng.lognormal(mean=np.log(36200.0), sigma=0.35, size=n_wave)).astype(np.int32)
    miss_idx = rng.choice(n_wave, size=38, replace=False)
    exp_22[miss_idx[:22]] = -8
    exp_22[miss_idx[22:]] = -9
    hsize_22 = rng.choice([1, 2, 3, 4, 5, 6], size=n_wave, p=[0.08, 0.25, 0.31, 0.22, 0.10, 0.04]).astype(np.int32)

    dta_22 = raw_dir / "household_welfare_2022.dta"
    pd.DataFrame(
        {
            "hhid": hhid_22,
            "prov_code": prov_22,
            "fincome22": inc_22_wanyuan,
            "q_welfare22": sat_22_rev,
            "fexp22": exp_22,
            "hsize22": hsize_22,
        }
    ).to_stata(
        dta_22,
        write_index=False,
        version=118,
        variable_labels={
            "hhid": "家庭唯一识别码",
            "prov_code": "省级行政区划代码",
            "fincome22": "2022年家庭可支配年收入（单位：万元）",
            "q_welfare22": "2022年家庭福利满意度（1=非常满意，5=非常不满意）",
            "fexp22": "2022年家庭年消费支出（单位：元，-8跳答/-9拒答）",
            "hsize22": "2022年家庭常住人口数（人）",
        },
        value_labels={
            "q_welfare22": {
                1: "非常满意",
                2: "比较满意",
                3: "一般",
                4: "不太满意",
                5: "非常不满意",
            },
            "fexp22": {
                -8: "不适用/问卷跳答",
                -9: "系统缺失/拒绝回答",
            },
        },
    )

    spec_raw = raw_dir / "spec_raw_traps.yaml"
    spec_raw.write_text(
        """survey_name: ChinaWelfareShowcase_RawTraps
description: 原始未修复口径的 2018-2022 家庭福利追踪调查（用于触发三大确定性探针 CRITICAL 告警）
id_col: hhid
wave_col: wave
preserve_missing_flags: true

waves:
  - wave: 2018
    path: household_welfare_2018.dta
  - wave: 2022
    path: household_welfare_2022.dta

variables:
  - target_var: disposable_income
    label: 家庭可支配年收入
    var_type: continuous
    unit: 元
    waves:
      2018:
        raw_var: fincome18
      2022:
        raw_var: fincome22

  - target_var: welfare_satisfaction
    label: 家庭福利满意度
    var_type: ordinal
    unit: 1-5分(5=非常满意)
    waves:
      2018:
        raw_var: q_welfare18
      2022:
        raw_var: q_welfare22

  - target_var: household_consumption
    label: 家庭年消费支出
    var_type: continuous
    unit: 元
    waves:
      2018:
        raw_var: fexp18
      2022:
        raw_var: fexp22

  - target_var: household_size
    label: 家庭常住人口数
    var_type: continuous
    unit: 人
    waves:
      2018:
        raw_var: hsize18
      2022:
        raw_var: hsize22
""",
        encoding="utf-8",
    )

    spec_fixed = raw_dir / "spec_fixed.yaml"
    spec_fixed.write_text(
        """survey_name: ChinaWelfareShowcase_CleanFixed
description: 按确定性探针修复建议完成口径统一后的 2018-2022 家庭福利追踪面板（0 CRITICAL 告警）
id_col: hhid
wave_col: wave
preserve_missing_flags: true

waves:
  - wave: 2018
    path: household_welfare_2018.dta
  - wave: 2022
    path: household_welfare_2022.dta

variables:
  - target_var: disposable_income
    label: 家庭可支配年收入
    var_type: continuous
    unit: 元
    waves:
      2018:
        raw_var: fincome18
      2022:
        raw_var: fincome22
        scale_factor: 10000
        transform_note: 2022波次问卷以万元记录，乘10000对齐至2018年元口径

  - target_var: welfare_satisfaction
    label: 家庭福利满意度
    var_type: ordinal
    unit: 1-5分(5=非常满意)
    waves:
      2018:
        raw_var: q_welfare18
      2022:
        raw_var: q_welfare22
        invert_scale: [1, 5]
        transform_note: 2022波次满意度选项反向(1=非常满意)，按6-x翻转还原

  - target_var: household_consumption
    label: 家庭年消费支出
    var_type: continuous
    unit: 元
    waves:
      2018:
        raw_var: fexp18
      2022:
        raw_var: fexp22
        missing_codes: [-8, -9]
        transform_note: 将-8(跳答)与-9(拒答)置空并在 household_consumption__raw_missing 留痕

  - target_var: household_size
    label: 家庭常住人口数
    var_type: continuous
    unit: 人
    waves:
      2018:
        raw_var: hsize18
      2022:
        raw_var: hsize22
""",
        encoding="utf-8",
    )

    return dta_18, dta_22, spec_raw, spec_fixed


def generate_all_dirty_data(raw_dir: Path = RAW_DATA_DIR) -> dict[str, Path]:
    """一键生成全部大案例原始多源脏数据与 YAML 规范。"""
    raw_dir.mkdir(parents=True, exist_ok=True)
    county_panel, county_coords = _generate_county_panel_and_coords(raw_dir)
    left_firms, right_firms = _generate_firm_datasets(raw_dir)
    dta_18, dta_22, spec_raw, spec_fixed = _generate_household_dta_and_specs(raw_dir)
    return {
        "county_panel": county_panel,
        "county_coords": county_coords,
        "left_firms": left_firms,
        "right_firms": right_firms,
        "dta_18": dta_18,
        "dta_22": dta_22,
        "spec_raw": spec_raw,
        "spec_fixed": spec_fixed,
    }


if __name__ == "__main__":
    files = generate_all_dirty_data()
    for k, p in files.items():
        print(f"[generated] {k}: {p}")
