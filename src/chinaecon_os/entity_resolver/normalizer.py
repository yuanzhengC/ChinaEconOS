"""中文企业与机构名称确定性归一化与结构化拆解模块（``normalizer.py``）。

核心职责：
1. 全角转半角、异体括号统一、去除多余空白与无意义标点、英文统一大写；
2. 结构化拆解 ``province_city``、``brand_core``、``industry_desc``、``org_suffix``；
3. 严格识别分支机构（``分公司``/``分支机构``/``分行``/``支行``/``营业部``/``办事处``/``分厂``/``门店`` 等），
   从源头阻断“总公司 vs 分公司”与“跨省同名无关联企业”的灾难性误配。
"""

from __future__ import annotations

import re

from chinaecon_os.entity_resolver.models import NormalizedFirmName

# 常见省级与重点城市前缀 -> 2 位标准省级代码（用于跨省同名防误配）
_REGION_TO_PROVINCE_CODE: dict[str, str] = {
    # 省级全称与简称
    "北京市": "11", "北京": "11",
    "天津市": "12", "天津": "12",
    "河北省": "13", "河北": "13",
    "山西省": "14", "山西": "14",
    "内蒙古自治区": "15", "内蒙古": "15",
    "辽宁省": "21", "辽宁": "21",
    "吉林省": "22", "吉林": "22",
    "黑龙江省": "23", "黑龙江": "23",
    "上海市": "31", "上海": "31",
    "江苏省": "32", "江苏": "32",
    "浙江省": "33", "浙江": "33",
    "安徽省": "34", "安徽": "34",
    "福建省": "35", "福建": "35",
    "江西省": "36", "江西": "36",
    "山东省": "37", "山东": "37",
    "河南省": "41", "河南": "41",
    "湖北省": "42", "湖北": "42",
    "湖南省": "43", "湖南": "43",
    "广东省": "44", "广东": "44",
    "广西壮族自治区": "45", "广西": "45",
    "海南省": "46", "海南": "46",
    "重庆市": "50", "重庆": "50",
    "四川省": "51", "四川": "51",
    "贵州省": "52", "贵州": "52",
    "云南省": "53", "云南": "53",
    "西藏自治区": "54", "西藏": "54",
    "陕西省": "61", "陕西": "61",
    "甘肃省": "62", "甘肃": "62",
    "青海省": "63", "青海": "63",
    "宁夏回族自治区": "64", "宁夏": "64",
    "新疆维吾尔自治区": "65", "新疆": "65",
    # 高频地级市/副省级城市前缀（用于企业名前缀归属省份）
    "石家庄市": "13", "石家庄": "13", "唐山市": "13", "唐山": "13", "保定市": "13", "保定": "13",
    "太原市": "14", "太原": "14", "呼和浩特市": "15", "呼和浩特": "15", "包头市": "15", "包头": "15",
    "沈阳市": "21", "沈阳": "21", "大连市": "21", "大连": "21",
    "长春市": "22", "长春": "22", "哈尔滨市": "23", "哈尔滨": "23",
    "南京市": "32", "南京": "32", "无锡市": "32", "无锡": "32", "苏州市": "32", "苏州": "32",
    "常州市": "32", "常州": "32", "南通市": "32", "南通": "32", "连云港市": "32", "连云港": "32",
    "杭州市": "33", "杭州": "33", "宁波市": "33", "宁波": "33", "温州市": "33", "温州": "33",
    "嘉兴市": "33", "嘉兴": "33", "绍兴市": "33", "绍兴": "33", "金华市": "33", "金华": "33",
    "合肥市": "34", "合肥": "34", "芜湖市": "34", "芜湖": "34", "马鞍山市": "34", "马鞍山": "34",
    "福州市": "35", "福州": "35", "厦门市": "35", "厦门": "35", "泉州市": "35", "泉州": "35",
    "宁德市": "35", "宁德": "35", "南昌市": "36", "南昌": "36",
    "济南市": "37", "济南": "37", "青岛市": "37", "青岛": "37", "烟台市": "37", "烟台": "37",
    "潍坊市": "37", "潍坊": "37", "郑州市": "41", "郑州": "41", "洛阳市": "41", "洛阳": "41",
    "武汉市": "42", "武汉": "42", "宜昌市": "42", "宜昌": "42", "襄阳市": "42", "襄阳": "42",
    "长沙市": "43", "长沙": "43", "株洲市": "43", "株洲": "43",
    "广州市": "44", "广州": "44", "深圳市": "44", "深圳": "44", "珠海市": "44", "珠海": "44",
    "佛山市": "44", "佛山": "44", "东莞市": "44", "东莞": "44", "中山市": "44", "中山": "44",
    "惠州市": "44", "惠州": "44", "南宁市": "45", "南宁": "45", "海口市": "46", "海口": "46",
    "成都市": "51", "成都": "51", "绵阳市": "51", "绵阳": "51", "宜宾市": "51", "宜宾": "51",
    "贵阳市": "52", "贵阳": "52", "昆明市": "53", "昆明": "53",
    "西安市": "61", "西安": "61", "咸阳市": "61", "咸阳": "61",
    "兰州市": "62", "兰州": "62", "乌鲁木齐市": "65", "乌鲁木齐": "65",
}

# 按长度降序匹配地域词
_SORTED_REGIONS: tuple[str, ...] = tuple(
    sorted(_REGION_TO_PROVINCE_CODE.keys(), key=len, reverse=True)
)

# 企业法定组织形式后缀（按长度降序）
_ORG_SUFFIXES: tuple[str, ...] = (
    "股份合作有限公司",
    "农民专业合作社",
    "股份经济合作社",
    "有限责任公司",
    "股份有限公司",
    "集团有限公司",
    "发展有限公司",
    "股份合作社",
    "专业合作社",
    "经济合作社",
    "合伙企业",
    "有限公司",
    "集团公司",
    "总公司",
    "合作社",
    "研究所",
    "研究院",
    "设计院",
    "事务所",
    "经营部",
    "中心",
    "总厂",
    "公司",
)

# 分支机构尾缀关键字（严禁与母公司混同）
_BRANCH_KEYWORDS: tuple[str, ...] = (
    "分支机构",
    "股份分公司",
    "分公司",
    "营业部",
    "营业厅",
    "办事处",
    "代表处",
    "分理处",
    "储蓄所",
    "直属库",
    "支行",
    "分行",
    "分厂",
    "分院",
    "分社",
    "分店",
    "门店",
    "分部",
)

_BRANCH_PATTERN = re.compile(
    r"(?P<branch>[^()（）]{0,18}?(?:" + "|".join(_BRANCH_KEYWORDS) + r"))$"
)

# 常见行业描述尾缀（按长度降序，仅在保留 >= 2 个字号字符时剥离）
_INDUSTRY_TERMS: tuple[str, ...] = (
    "生物医疗电子",
    "新能源科技",
    "稀土新材料",
    "数字技术",
    "信息技术",
    "信息科技",
    "信息服务",
    "电子科技",
    "网络科技",
    "数据科技",
    "智能装备",
    "调味食品",
    "软件科技",
    "医药科技",
    "硅材料",
    "新材料",
    "半导体",
    "新能源",
    "实业集团",
    "科技集团",
    "工业集团",
    "控股集团",
    "汽车集团",
    "智能",
    "科技",
    "技术",
    "实业",
    "电器",
    "智家",
    "汽车",
    "医药",
    "医疗",
    "电子",
    "软件",
    "网络",
    "数据",
    "信息",
    "服务",
    "能源",
    "绿能",
    "电力",
    "电网",
    "重工",
    "装备",
    "机械",
    "制造",
    "材料",
    "化工",
    "建筑",
    "地产",
    "置业",
    "控股",
    "投资",
    "金融",
    "保险",
    "证券",
    "物流",
    "贸易",
    "商贸",
    "商业",
    "食品",
    "饮料",
    "酒业",
    "酒厂",
    "酒",
    "玻璃",
    "通信",
    "通讯",
    "传媒",
    "文化",
    "教育",
    "咨询",
    "管理",
    "工业",
    "集团",
    "企业",
    "股份",
)

_USCC_PATTERN = re.compile(r"^[0-9A-HJ-NPQRTUWXY]{18}$")


def fullwidth_to_halfwidth(text: str) -> str:
    """将全角 ASCII 字符与全角空格转换为半角字符。"""
    chars: list[str] = []
    for ch in text:
        code = ord(ch)
        if code == 0x3000:
            chars.append(" ")
        elif 0xFF01 <= code <= 0xFF5E:
            chars.append(chr(code - 0xFEE0))
        else:
            chars.append(ch)
    return "".join(chars)


def normalize_uscc(raw_uscc: str | None) -> str | None:
    """清洗并校验 18 位统一社会信用代码（USCC）；无效或空值返回 None。"""
    if raw_uscc is None:
        return None
    cleaned = re.sub(r"\s+", "", fullwidth_to_halfwidth(str(raw_uscc))).upper()
    if not cleaned or cleaned in {"NAN", "NONE", "NULL"}:
        return None
    return cleaned if _USCC_PATTERN.match(cleaned) else None


def normalize_firm_text(raw_name: str) -> str:
    """执行确定性文本归一化：全角转半角、异体括号统一、去除多余空白与无意义标点。"""
    text = fullwidth_to_halfwidth(str(raw_name).strip())
    # 统一各类异体括号为半角圆括号 ()
    text = re.sub(r"[【〔［\[\{「『（]", "(", text)
    text = re.sub(r"[】〕］\]\}」』）]", ")", text)
    # 去除空括号
    text = re.sub(r"\(\s*\)", "", text)
    # 去除多余空白及无意义标点（保留中文、英文、数字、圆括号与连字符/点号内联）
    text = re.sub(r"[\s·•,，、;；:：!！?？\"'‘’“”《》<>~～_]+", "", text)
    # 英文统一大写（如 BOE / CATL / A）
    return text.upper()


def _extract_branch_info(normalized: str) -> tuple[bool, str | None, str]:
    """检测并剥离分支机构尾缀，返回 ``(is_branch, branch_label, parent_body)``。"""
    # 情况 A：形如“中国银行股份有限公司北京分行”——先识别法定组织后缀之后紧跟的分支尾缀
    for suffix in _ORG_SUFFIXES:
        idx = normalized.find(suffix)
        if idx > 0:
            after_suffix = normalized[idx + len(suffix) :]
            if after_suffix and any(after_suffix.endswith(kw) for kw in _BRANCH_KEYWORDS):
                return True, after_suffix, normalized[: idx + len(suffix)]

    # 情况 B：无显式组织后缀但直接以分支机构结尾，如“华为技术北京办事处”“招商银行朝阳支行”
    for kw in _BRANCH_KEYWORDS:
        if normalized.endswith(kw) and len(normalized) > len(kw) + 1:
            # 尽量提取紧贴分支关键字前的地域/序数限定词（如“北京分行”“第二分厂”）
            matched = _BRANCH_PATTERN.search(normalized)
            if matched:
                branch_seg = matched.group("branch")
                # 若正则吃进了整个企业名，则仅将末尾关键字或“地域+关键字”作为分支标签
                if len(branch_seg) >= len(normalized) - 1:
                    branch_seg = kw
                    for region in _SORTED_REGIONS:
                        if normalized.endswith(region + kw) and len(normalized) > len(region + kw) + 1:
                            branch_seg = region + kw
                            break
                parent_part = normalized[: len(normalized) - len(branch_seg)]
                return True, branch_seg, parent_part
    return False, None, normalized


def _extract_region(body: str) -> tuple[str | None, str | None, str]:
    """提取前缀或括号内的行政区划，返回 ``(province_city, province_code, remaining_body)``。"""
    # 1. 先检查括号内地域，如“腾讯科技(深圳)有限公司”或“(深圳)万科企业”
    paren_match = re.search(r"\(([^()]+)\)", body)
    paren_region: str | None = None
    paren_prov_code: str | None = None
    cleaned_body = body
    if paren_match:
        inner = paren_match.group(1)
        if inner in _REGION_TO_PROVINCE_CODE:
            paren_region = inner
            paren_prov_code = _REGION_TO_PROVINCE_CODE[inner]
            cleaned_body = (body[: paren_match.start()] + body[paren_match.end() :]).strip()
        elif inner in {"中国", "集团"}:
            # 保留“(中国)”/“(集团)”对字号不造成干扰，去除括号壳
            cleaned_body = (body[: paren_match.start()] + body[paren_match.end() :]).strip()

    # 2. 检查开头地域前缀（仅当剥离地域后剩余长度 >= 2 时生效，避免把“中国银行”剥成“银行”）
    for region in _SORTED_REGIONS:
        if cleaned_body.startswith(region):
            rest = cleaned_body[len(region) :]
            if len(rest) >= 2:
                return region, _REGION_TO_PROVINCE_CODE[region], rest

    return paren_region, paren_prov_code, cleaned_body


def normalize_firm_name(raw_name: str) -> NormalizedFirmName:
    """对中文企业/机构名称执行确定性归一化与结构化拆解。

    Args:
        raw_name: 原始企业或机构名称。

    Returns:
        结构化 ``NormalizedFirmName`` Pydantic 模型。
    """
    normalized = normalize_firm_text(raw_name)
    if not normalized:
        return NormalizedFirmName(raw_name=str(raw_name), normalized_name="")

    # 1. 分支机构严格识别与剥离
    is_branch, branch_label, parent_candidate = _extract_branch_info(normalized)
    working = parent_candidate if is_branch else normalized

    # 2. 剥离法定组织形式后缀
    org_suffix = ""
    base_no_suffix = working
    for suffix in _ORG_SUFFIXES:
        if working.endswith(suffix) and len(working) > len(suffix):
            org_suffix = suffix
            base_no_suffix = working[: -len(suffix)]
            break

    # 3. 提取地域前缀或括号内地域
    province_city, province_code, core_and_industry = _extract_region(base_no_suffix)

    # 若剥离了括号内的“(集团)”但未提取 org_suffix，再做一次清理
    core_and_industry = re.sub(r"[()]", "", core_and_industry)

    # 4. 从右侧迭代剥离行业描述词，保留核心字号（至少 2 个字符）
    industry_parts: list[str] = []
    brand_core = core_and_industry
    changed = True
    while changed and len(brand_core) > 2:
        changed = False
        for term in _INDUSTRY_TERMS:
            if brand_core.endswith(term) and len(brand_core) - len(term) >= 2:
                industry_parts.insert(0, term)
                brand_core = brand_core[: -len(term)]
                changed = True
                break

    industry_desc = "".join(industry_parts)
    # 极端情形保底：若字号过短，回退至未去后缀主体
    if not brand_core:
        brand_core = base_no_suffix or normalized

    return NormalizedFirmName(
        raw_name=str(raw_name),
        normalized_name=normalized,
        province_city=province_city,
        province_code=province_code,
        brand_core=brand_core,
        industry_desc=industry_desc,
        org_suffix=org_suffix,
        is_branch=is_branch,
        branch_label=branch_label,
        parent_normalized_name=parent_candidate if is_branch else None,
        base_name_no_suffix=base_no_suffix,
    )
