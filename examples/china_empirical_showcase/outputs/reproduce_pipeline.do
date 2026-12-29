* ==============================================================================
* ChinaEconOS 学术级透明复现脚本（Stata 17/18 .do）
* ------------------------------------------------------------------------------
* 流水线名称 : 《区域政策、企业绿色创新与家庭福利》多源脏数据全链路治理
* Run ID     : run_china_empirical_showcase
* 生成时间   : 2026-12-29 04:08:24 UTC
* 审计不变量 : dropped_rows == 0（严格禁止静默丢弃观测）
* 说明       : 本脚本由 ChinaEconOS lineage_compiler 自动编译，脱离 ChinaEconOS
*              即可在标准 Stata 17/18 环境中透明审阅与逐步复现。
* ==============================================================================

version 17
clear all
set more off
capture log close
log using "reproduce_pipeline.log", replace text

* 创建独立复现产物目录
capture mkdir "reproduced_outputs"

* ------------------------------------------------------------------------------
* 0. 原始输入数据 SHA-256 指纹核验清单（投稿/审稿核对基准）
* ------------------------------------------------------------------------------
*   [INPUT] county_policy_panel.csv | rows=23 | sha256=eddc78739db7166cfd2ab4291ee833998b706e3d0967c6b1c9effe2d2931be22
*           path: C:/Users/86150/Desktop/ChinaEconOS/examples/china_empirical_showcase/raw_data/county_policy_panel.csv
*   [INPUT] listed_green_patents.csv | rows=9 | sha256=648bf99048afcd6e44a6e1aa6a5d95c2635d7534105d73867ab696e2252127f4
*           path: C:/Users/86150/Desktop/ChinaEconOS/examples/china_empirical_showcase/raw_data/listed_green_patents.csv
*   [INPUT] csmar_firms_reference.csv | rows=9 | sha256=a7b5255f9ee66748f4d06d9e8fa17a2bbb0f61605346f20fd4900472111aef18
*           path: C:/Users/86150/Desktop/ChinaEconOS/examples/china_empirical_showcase/raw_data/csmar_firms_reference.csv
*   [INPUT] household_welfare_2018.dta | rows=300 | sha256=da04cdeeb64d6f5c4d48d684b1601114c95d622422a6603bd3a89b58712ad1d2
*           path: C:/Users/86150/Desktop/ChinaEconOS/examples/china_empirical_showcase/raw_data/household_welfare_2018.dta
*   [INPUT] household_welfare_2022.dta | rows=300 | sha256=ef7052f65a1e822dd4ecc6f7812138483cc5bc036f44ef0ccfed43e51a86d37c
*           path: C:/Users/86150/Desktop/ChinaEconOS/examples/china_empirical_showcase/raw_data/household_welfare_2022.dta

* ==============================================================================
* Step 1 [geo_lineage]: 行政区划跨年面板对齐（2022基准口径）
* Step ID    : geo_lineage_e1591070
* 输入/输出  : 23 行 -> 24 行（dropped_rows = 0）
* ==============================================================================
* 1) 导入原始面板与确定性行政区划 Crosswalk 映射表（基准年: 2022）
import delimited using "C:/Users/86150/Desktop/ChinaEconOS/examples/china_empirical_showcase/outputs/intermediate/county_crosswalk_2022.csv", clear encoding("utf-8") stringcols(_all)
destring source_row_index year weight, replace force
tempfile geo_crosswalk_1
save `geo_crosswalk_1', replace

import delimited using "C:/Users/86150/Desktop/ChinaEconOS/examples/china_empirical_showcase/raw_data/county_policy_panel.csv", clear encoding("utf-8")
gen long source_row_index = _n - 1
merge 1:m source_row_index using `geo_crosswalk_1', keep(master match) nogenerate

* 2) 处理一拆多（1-to-N）与多合一（N-to-1）口径（策略: proportional）
replace gdp_billion = gdp_billion * weight if !missing(target_adcode) & !missing(weight)
replace green_policy_fund = green_policy_fund * weight if !missing(target_adcode) & !missing(weight)

* 3) 按目标基准口径 (target_adcode, year) 汇总合并区域并保留未匹配观测
preserve
keep if !missing(target_adcode) & target_adcode != ""
collapse (sum) gdp_billion green_policy_fund (first) target_name match_status, by(target_adcode year)
tempfile geo_matched_1
save `geo_matched_1', replace
restore

keep if missing(target_adcode) | target_adcode == ""
append using `geo_matched_1'

summarize gdp_billion green_policy_fund
tabulate match_status, missing
export delimited using "reproduced_outputs/geo_lineage_e1591070_geo_aligned.csv", replace
display as result "✓ Step 1 (geo_lineage) 复现完成"


* ==============================================================================
* Step 2 [entity_resolver]: 中文企业多源实体三级消歧与分支隔离
* Step ID    : entity_resolver_d428e90c
* 输入/输出  : 9 行 -> 9 行（dropped_rows = 0）
* ==============================================================================
* 1) 导入左表企业样本、确定性/三阶消歧映射表与灰区复核队列
import delimited using "C:/Users/86150/Desktop/ChinaEconOS/examples/china_empirical_showcase/outputs/intermediate/firm_matches_raw.csv", clear encoding("utf-8") stringcols(_all)
tempfile entity_matches_2
save `entity_matches_2', replace

import delimited using "C:/Users/86150/Desktop/ChinaEconOS/examples/china_empirical_showcase/raw_data/listed_green_patents.csv", clear encoding("utf-8") stringcols(_all)
rename patent_applicant_id left_id
merge 1:1 left_id using `entity_matches_2', keep(master match) nogenerate

* 2) 检查三阶仲裁分布与总分公司硬隔离 / 跨省同名冲突标记
*    注：Tier 3 灰区样本复核表见 C:/Users/86150/Desktop/ChinaEconOS/examples/china_empirical_showcase/outputs/intermediate/firm_review_queue.csv
tabulate match_tier match_status, missing
export delimited using "reproduced_outputs/entity_resolver_d428e90c_entity_matched.csv", replace
display as result "✓ Step 2 (entity_resolver) 复现完成"


* ==============================================================================
* Step 3 [survey_harmonizer]: 微观追踪调查跨波次语义对齐与探针诊断（ChinaWelfareShowcase_RawTraps）
* Step ID    : survey_harmonizer_b19448c7
* 输入/输出  : 600 行 -> 600 行（dropped_rows = 0）
* ==============================================================================
* 1) 逐波次加载原始微观调查数据，执行特殊缺失置空(mvdecode)、重编码、量表反转与单位换算
* --- Wave 2018: C:/Users/86150/Desktop/ChinaEconOS/examples/china_empirical_showcase/raw_data/household_welfare_2018.dta ---
use "C:/Users/86150/Desktop/ChinaEconOS/examples/china_empirical_showcase/raw_data/household_welfare_2018.dta", clear
gen int wave = 2018
tostring hhid, replace force

* 变量 disposable_income <- 原始列 fincome18 (家庭可支配年收入)
capture confirm variable fincome18
if _rc == 0 {
    clonevar disposable_income = fincome18
    gen str16 disposable_income__raw_missing = ""
}
else {
    gen double disposable_income = .
}
* 变量 welfare_satisfaction <- 原始列 q_welfare18 (家庭福利满意度)
capture confirm variable q_welfare18
if _rc == 0 {
    clonevar welfare_satisfaction = q_welfare18
    gen str16 welfare_satisfaction__raw_missing = ""
}
else {
    gen double welfare_satisfaction = .
}
* 变量 household_consumption <- 原始列 fexp18 (家庭年消费支出)
capture confirm variable fexp18
if _rc == 0 {
    clonevar household_consumption = fexp18
    gen str16 household_consumption__raw_missing = ""
}
else {
    gen double household_consumption = .
}
* 变量 household_size <- 原始列 hsize18 (家庭常住人口数)
capture confirm variable hsize18
if _rc == 0 {
    clonevar household_size = hsize18
    gen str16 household_size__raw_missing = ""
}
else {
    gen double household_size = .
}

keep hhid wave disposable_income disposable_income__raw_missing welfare_satisfaction welfare_satisfaction__raw_missing household_consumption household_consumption__raw_missing household_size household_size__raw_missing
tempfile survey_wave_3_2018
save `survey_wave_3_2018', replace
* --- Wave 2022: C:/Users/86150/Desktop/ChinaEconOS/examples/china_empirical_showcase/raw_data/household_welfare_2022.dta ---
use "C:/Users/86150/Desktop/ChinaEconOS/examples/china_empirical_showcase/raw_data/household_welfare_2022.dta", clear
gen int wave = 2022
tostring hhid, replace force

* 变量 disposable_income <- 原始列 fincome22 (家庭可支配年收入)
capture confirm variable fincome22
if _rc == 0 {
    clonevar disposable_income = fincome22
    gen str16 disposable_income__raw_missing = ""
}
else {
    gen double disposable_income = .
}
* 变量 welfare_satisfaction <- 原始列 q_welfare22 (家庭福利满意度)
capture confirm variable q_welfare22
if _rc == 0 {
    clonevar welfare_satisfaction = q_welfare22
    gen str16 welfare_satisfaction__raw_missing = ""
}
else {
    gen double welfare_satisfaction = .
}
* 变量 household_consumption <- 原始列 fexp22 (家庭年消费支出)
capture confirm variable fexp22
if _rc == 0 {
    clonevar household_consumption = fexp22
    gen str16 household_consumption__raw_missing = ""
}
else {
    gen double household_consumption = .
}
* 变量 household_size <- 原始列 hsize22 (家庭常住人口数)
capture confirm variable hsize22
if _rc == 0 {
    clonevar household_size = hsize22
    gen str16 household_size__raw_missing = ""
}
else {
    gen double household_size = .
}

keep hhid wave disposable_income disposable_income__raw_missing welfare_satisfaction welfare_satisfaction__raw_missing household_consumption household_consumption__raw_missing household_size household_size__raw_missing
tempfile survey_wave_3_2022
save `survey_wave_3_2022', replace

* 2) 纵向拼接跨波次长面板（严守 dropped_rows == 0）并分波次输出描述性统计核查
use `survey_wave_3_2018', clear
append using `survey_wave_3_2022'

bysort wave: summarize disposable_income welfare_satisfaction household_consumption household_size
export delimited using "reproduced_outputs/survey_harmonizer_b19448c7_survey_harmonized.csv", replace
save "reproduced_outputs/survey_harmonizer_b19448c7_survey_harmonized.dta", replace
display as result "✓ Step 3 (survey_harmonizer) 复现完成"

* ==============================================================================
* Step 4 [survey_harmonizer]: 微观追踪调查跨波次语义对齐与探针诊断（ChinaWelfareShowcase_CleanFixed）
* Step ID    : survey_harmonizer_e81fc158
* 输入/输出  : 600 行 -> 600 行（dropped_rows = 0）
* ==============================================================================
* 1) 逐波次加载原始微观调查数据，执行特殊缺失置空(mvdecode)、重编码、量表反转与单位换算
* --- Wave 2018: C:/Users/86150/Desktop/ChinaEconOS/examples/china_empirical_showcase/raw_data/household_welfare_2018.dta ---
use "C:/Users/86150/Desktop/ChinaEconOS/examples/china_empirical_showcase/raw_data/household_welfare_2018.dta", clear
gen int wave = 2018
tostring hhid, replace force

* 变量 disposable_income <- 原始列 fincome18 (家庭可支配年收入)
capture confirm variable fincome18
if _rc == 0 {
    clonevar disposable_income = fincome18
    gen str16 disposable_income__raw_missing = ""
}
else {
    gen double disposable_income = .
}
* 变量 welfare_satisfaction <- 原始列 q_welfare18 (家庭福利满意度)
capture confirm variable q_welfare18
if _rc == 0 {
    clonevar welfare_satisfaction = q_welfare18
    gen str16 welfare_satisfaction__raw_missing = ""
}
else {
    gen double welfare_satisfaction = .
}
* 变量 household_consumption <- 原始列 fexp18 (家庭年消费支出)
capture confirm variable fexp18
if _rc == 0 {
    clonevar household_consumption = fexp18
    gen str16 household_consumption__raw_missing = ""
}
else {
    gen double household_consumption = .
}
* 变量 household_size <- 原始列 hsize18 (家庭常住人口数)
capture confirm variable hsize18
if _rc == 0 {
    clonevar household_size = hsize18
    gen str16 household_size__raw_missing = ""
}
else {
    gen double household_size = .
}

keep hhid wave disposable_income disposable_income__raw_missing welfare_satisfaction welfare_satisfaction__raw_missing household_consumption household_consumption__raw_missing household_size household_size__raw_missing
tempfile survey_wave_4_2018
save `survey_wave_4_2018', replace
* --- Wave 2022: C:/Users/86150/Desktop/ChinaEconOS/examples/china_empirical_showcase/raw_data/household_welfare_2022.dta ---
use "C:/Users/86150/Desktop/ChinaEconOS/examples/china_empirical_showcase/raw_data/household_welfare_2022.dta", clear
gen int wave = 2022
tostring hhid, replace force

* 变量 disposable_income <- 原始列 fincome22 (家庭可支配年收入)
capture confirm variable fincome22
if _rc == 0 {
    clonevar disposable_income = fincome22
    gen str16 disposable_income__raw_missing = ""
    * 单位换算倍率 x10000.0
    replace disposable_income = disposable_income * 10000.0 if !missing(disposable_income)
}
else {
    gen double disposable_income = .
}
* 变量 welfare_satisfaction <- 原始列 q_welfare22 (家庭福利满意度)
capture confirm variable q_welfare22
if _rc == 0 {
    clonevar welfare_satisfaction = q_welfare22
    gen str16 welfare_satisfaction__raw_missing = ""
    * 有序量表方向反转 [1.0, 5.0]
    replace welfare_satisfaction = (1.0 + 5.0) - welfare_satisfaction if !missing(welfare_satisfaction)
}
else {
    gen double welfare_satisfaction = .
}
* 变量 household_consumption <- 原始列 fexp22 (家庭年消费支出)
capture confirm variable fexp22
if _rc == 0 {
    clonevar household_consumption = fexp22
    gen str16 household_consumption__raw_missing = ""
    replace household_consumption__raw_missing = "-8" if household_consumption == -8
    replace household_consumption__raw_missing = "-9" if household_consumption == -9
    mvdecode household_consumption, mv(-8 -9)
}
else {
    gen double household_consumption = .
}
* 变量 household_size <- 原始列 hsize22 (家庭常住人口数)
capture confirm variable hsize22
if _rc == 0 {
    clonevar household_size = hsize22
    gen str16 household_size__raw_missing = ""
}
else {
    gen double household_size = .
}

keep hhid wave disposable_income disposable_income__raw_missing welfare_satisfaction welfare_satisfaction__raw_missing household_consumption household_consumption__raw_missing household_size household_size__raw_missing
tempfile survey_wave_4_2022
save `survey_wave_4_2022', replace

* 2) 纵向拼接跨波次长面板（严守 dropped_rows == 0）并分波次输出描述性统计核查
use `survey_wave_4_2018', clear
append using `survey_wave_4_2022'

bysort wave: summarize disposable_income welfare_satisfaction household_consumption household_size
export delimited using "reproduced_outputs/survey_harmonizer_e81fc158_survey_harmonized.csv", replace
save "reproduced_outputs/survey_harmonizer_e81fc158_survey_harmonized.dta", replace
display as result "✓ Step 4 (survey_harmonizer) 复现完成"

* ==============================================================================
* 全流程复现结束
* ==============================================================================
display as result "✓ ChinaEconOS 全链路 Stata 复现脚本执行完毕（Run ID: run_china_empirical_showcase）"
log close