#!/usr/bin/env python3
"""生成 Phase 3 演示用两期高仿真中国微观家庭/农户调研 Stata ``.dta`` 数据集。

产物：
- ``examples/survey_demo/survey_2018.dta``（2018 年基准波次，240 户，含完整中文变量标签与值标签）
- ``examples/survey_demo/survey_2022.dta``（2022 年追踪波次，240 户，210 户跨期平衡 + 30 户新增）

故意在 ``survey_2022.dta`` 中植入中国微观调查（CFPS/CHFS/CGSS/CHARLS）最常见的三大跨期数据陷阱：
1. **单位突变陷阱（``fincome22``）**：2018 年以「元」计量（均值 ~6.3 万元），2022 年问卷改以「万元」计量（均值 ~6.5）；
2. **量表方向反转陷阱（``q_sat22``）**：2018 年 1=非常不满意…5=非常满意，2022 年问卷改为 1=非常满意…5=非常不满意；
3. **残余特殊缺失编码陷阱（``fexp22``）**：2022 年消费支出中混入 ``-8``（不适用/跳答）与 ``-9``（系统缺失/拒答）共 32 条。
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

DEMO_DIR = Path(__file__).resolve().parent


def generate_demo_dta_files(output_dir: Path = DEMO_DIR) -> tuple[Path, Path]:
    """生成确定性可复现的两期 Stata ``.dta`` 微观调研演示文件。"""
    output_dir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(20261229)

    # ------------------------------------------------------------------
    # Wave 2018: 240 户（HH_0001 .. HH_0240）
    # ------------------------------------------------------------------
    n_2018 = 240
    hhid_2018 = [f"HH_{i:04d}" for i in range(1, n_2018 + 1)]
    prov_choices = [11, 32, 33, 44, 51, 61]
    prov_2018 = rng.choice(prov_choices, size=n_2018).astype(np.int32)

    # 家庭年纯收入（元）：对数正态分布，中位数约 58,000 元，均值约 64,000 元
    inc_2018 = np.round(rng.lognormal(mean=np.log(58000.0), sigma=0.42, size=n_2018), 2)

    # 生活总体满意度（1=非常不满意 ... 5=非常满意）：左偏高满意分布（均值 ~3.75, 偏度 < 0）
    sat_probs_forward = [0.04, 0.08, 0.21, 0.42, 0.25]
    sat_2018 = rng.choice([1, 2, 3, 4, 5], size=n_2018, p=sat_probs_forward).astype(np.int32)

    # 家庭年总消费支出（元）：整型元，中位数约 33,000 元，均值约 35,500 元
    exp_2018 = np.round(rng.lognormal(mean=np.log(33000.0), sigma=0.36, size=n_2018)).astype(np.int32)

    # 家庭常住人口数（干净对照变量）
    hsize_2018 = rng.choice([1, 2, 3, 4, 5, 6], size=n_2018, p=[0.08, 0.24, 0.32, 0.22, 0.10, 0.04]).astype(np.int32)

    df_2018 = pd.DataFrame(
        {
            "hhid": hhid_2018,
            "prov_code": prov_2018,
            "fincome18": inc_2018,
            "q_sat18": sat_2018,
            "fexp18": exp_2018,
            "hsize18": hsize_2018,
        }
    )

    path_2018 = output_dir / "survey_2018.dta"
    df_2018.to_stata(
        path_2018,
        write_index=False,
        version=118,
        variable_labels={
            "hhid": "家庭唯一识别码",
            "prov_code": "省份国标代码",
            "fincome18": "2018年家庭年纯收入（单位：元）",
            "q_sat18": "2018年生活总体满意度（1=非常不满意，5=非常满意）",
            "fexp18": "2018年家庭年总消费支出（单位：元）",
            "hsize18": "2018年家庭常住人口数（人）",
        },
        value_labels={
            "q_sat18": {
                1: "非常不满意",
                2: "不太满意",
                3: "一般",
                4: "比较满意",
                5: "非常满意",
            },
        },
    )

    # ------------------------------------------------------------------
    # Wave 2022: 240 户（HH_0001 .. HH_0210 追踪 + HH_0241 .. HH_0270 新增）
    # ------------------------------------------------------------------
    n_2022 = 240
    hhid_2022 = [f"HH_{i:04d}" for i in range(1, 211)] + [f"HH_{i:04d}" for i in range(241, 271)]
    prov_2022 = np.concatenate([prov_2018[:210], rng.choice(prov_choices, size=30).astype(np.int32)])

    # 陷阱 1：收入口径由「元」突变为「万元」（实际收入稳健温和增长 +3.5%）
    inc_2022_yuan = rng.lognormal(mean=np.log(60000.0), sigma=0.42, size=n_2022)
    inc_2022_wanyuan = np.round(inc_2022_yuan / 10000.0, 4)

    # 陷阱 2：满意度量表方向反转（1=非常满意 ... 5=非常不满意），真实分布与 2018 一致
    sat_2022_true = rng.choice([1, 2, 3, 4, 5], size=n_2022, p=sat_probs_forward).astype(np.int32)
    sat_2022_reversed = (6 - sat_2022_true).astype(np.int32)

    # 陷阱 3：消费支出中混入未置空的 -8（不适用/跳答，18 条）与 -9（缺失/拒答，14 条）
    exp_2022 = np.round(rng.lognormal(mean=np.log(34000.0), sigma=0.36, size=n_2022)).astype(np.int32)
    missing_indices = rng.choice(n_2022, size=32, replace=False)
    exp_2022[missing_indices[:18]] = -8
    exp_2022[missing_indices[18:]] = -9

    # 干净对照变量：家庭常住人口数
    hsize_2022 = rng.choice([1, 2, 3, 4, 5, 6], size=n_2022, p=[0.08, 0.25, 0.31, 0.22, 0.10, 0.04]).astype(np.int32)

    df_2022 = pd.DataFrame(
        {
            "hhid": hhid_2022,
            "prov_code": prov_2022,
            "fincome22": inc_2022_wanyuan,
            "q_sat22": sat_2022_reversed,
            "fexp22": exp_2022,
            "hsize22": hsize_2022,
        }
    )

    path_2022 = output_dir / "survey_2022.dta"
    df_2022.to_stata(
        path_2022,
        write_index=False,
        version=118,
        variable_labels={
            "hhid": "家庭唯一识别码",
            "prov_code": "省份国标代码",
            "fincome22": "2022年家庭年纯收入（单位：万元）",
            "q_sat22": "2022年生活总体满意度（1=非常满意，5=非常不满意）",
            "fexp22": "2022年家庭年总消费支出（单位：元，-8跳答/-9缺失）",
            "hsize22": "2022年家庭常住人口数（人）",
        },
        value_labels={
            "q_sat22": {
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
    return path_2018, path_2022


if __name__ == "__main__":
    p18, p22 = generate_demo_dta_files()
    print(f"Generated: {p18}")
    print(f"Generated: {p22}")
