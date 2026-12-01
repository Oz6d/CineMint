"""手动添加的「规格」标签。

有些资源文件名本身缺少规格字样（1080p / AAC / WEBRip / BDrip / DV / DC…），
用户可以在作品详情或「全部文件」多选后手动补上。影序会先判断每个规格属于
哪一类附加信息（分辨率 / HDR / 来源 / 版本 / 发布标签 / 视频编码 / 音频 / 发布组），
再按影视库「命名与刮削 → 附加信息顺序」拼进整理后的文件名，而不是直接追加到末尾。

规格按条目保存在 `items.spec_tags`（JSON 字符串数组），读取时叠加到解析结果上，
不影响扫描写入的 `items.parsed`。
"""

from __future__ import annotations

import json
import re
import unicodedata
from typing import Any, Iterable

from ..db import execute, now, query_all
from .parser import (
    DIMENSION_RE,
    EDITION_RE,
    RELEASE_NOTES_RE,
    RESOLUTION_RE,
    TAG_RULES,
    canonical_resolution,
)
from .tag_dictionary import custom_fullmatch, is_custom_group

# 与命名模板里的附加信息字段保持一致（顺序即默认展示顺序）
SPEC_FIELDS = (
    "resolution",
    "hdr",
    "source",
    "edition",
    "release_notes",
    "video",
    "audio",
    "group",
)

FIELD_LABELS = {
    "resolution": "分辨率",
    "hdr": "HDR / 杜比视界",
    "source": "来源",
    "edition": "版本",
    "release_notes": "发布标签",
    "video": "视频编码",
    "audio": "音频",
    "group": "发布组",
}

MAX_SPECS = 12
MAX_LENGTH = 48
_INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def _clean(value: Any) -> str:
    text = unicodedata.normalize("NFKC", str(value or ""))
    text = _INVALID.sub(" ", text)
    text = re.sub(r"\s+", " ", text).strip(" .·-_")
    return text[:MAX_LENGTH].strip()


def split_spec_input(raw: str | Iterable[str] | None) -> list[str]:
    """把输入拆成规格列表：英文逗号分隔（顺带兼容中文逗号 / 分号 / 换行）。"""
    if raw is None:
        return []
    if isinstance(raw, str):
        parts = re.split(r"[,，;；\n\r]+", raw)
    else:
        parts = [str(item) for item in raw]
    result: list[str] = []
    seen: set[str] = set()
    for part in parts:
        text = _clean(part)
        if not text:
            continue
        key = text.casefold()
        if key in seen:
            continue
        seen.add(key)
        result.append(text)
    return result


def _resolution_value(value: str) -> str:
    text = value.strip()
    dimension = DIMENSION_RE.fullmatch(text)
    if dimension:
        return f"{int(dimension.group(2))}p"
    for match in RESOLUTION_RE.finditer(text):
        return canonical_resolution(match.group(0))
    return canonical_resolution(text)


def classify_spec(value: str) -> str:
    """判断规格属于哪一类附加信息；无法判断时归到「发布标签」。"""
    text = _clean(value)
    if not text:
        return ""
    # 分辨率：1080p / 2160P / 1920x1080 / 4K
    if RESOLUTION_RE.fullmatch(text) or re.fullmatch(r"\d{3,4}[pi]", text, re.I):
        return "resolution"
    # 音频 / 视频 / 来源 / HDR：优先整段匹配，避免 DTS-HD 被拆成来源
    for field, pattern in TAG_RULES:
        if pattern.fullmatch(text):
            return field
    # 版本：DC / 加长版 / Director's Cut
    if EDITION_RE.fullmatch(text) or custom_fullmatch("edition", text):
        return "edition"
    if custom_fullmatch("release_notes", text):
        return "release_notes"
    if custom_fullmatch("group", text):
        return "group"
    # 组合写法（如 TrueHD.7.1.Atmos、DTS-HD.MA.5.1）：取第一个命中的技术字段
    for field, pattern in TAG_RULES:
        if pattern.search(text):
            return field
    if RELEASE_NOTES_RE.fullmatch(text):
        return "release_notes"
    if is_custom_group(text):
        return "group"
    return "release_notes"


def normalize_spec_value(field: str, value: str) -> str:
    text = _clean(value)
    if field == "resolution":
        return _resolution_value(text)
    return text


def spec_mapping(specs: Iterable[str]) -> tuple[dict[str, str], list[dict[str, str]]]:
    """把规格列表映射成 {字段: 值}，返回 (映射, 每个规格的分类明细)。

    同一字段出现多个规格时只保留先输入的那个，其余放进明细里标记 ignored。
    """
    mapping: dict[str, str] = {}
    detail: list[dict[str, str]] = []
    for spec in specs:
        text = _clean(spec)
        if not text:
            continue
        field = classify_spec(text) or "release_notes"
        value = normalize_spec_value(field, text)
        if field in mapping:
            detail.append(
                {
                    "text": text,
                    "field": field,
                    "label": FIELD_LABELS.get(field, field),
                    "status": "ignored",
                    "reason": f"已有同类规格「{mapping[field]}」",
                }
            )
            continue
        mapping[field] = value
        detail.append(
            {
                "text": value,
                "field": field,
                "label": FIELD_LABELS.get(field, field),
                "status": "applied",
                "reason": "",
            }
        )
    return mapping, detail


def merge_specs(existing: Iterable[str], added: Iterable[str], mode: str = "append") -> list[str]:
    """合并已有规格与新输入的规格。

    append：追加；replace：整体覆盖；clear：清空；remove：只移除输入的规格，
    保留每个条目自己已有的其他规格（多选时不会把某个文件没有的规格补上去）。
    """
    if mode == "clear":
        return []
    result = split_spec_input(existing)
    added_list = split_spec_input(added)
    if mode == "replace":
        return added_list[:MAX_SPECS]
    if mode == "remove":
        remove_keys = {item.casefold() for item in added_list}
        return [item for item in result if item.casefold() not in remove_keys]
    seen = {item.casefold() for item in result}
    for item in added_list:
        if item.casefold() in seen:
            continue
        result.append(item)
        seen.add(item.casefold())
        if len(result) >= MAX_SPECS:
            break
    return result[:MAX_SPECS]


def load_spec_tags(value: Any) -> list[str]:
    """从数据库字段（JSON 字符串 / 列表）读取规格列表。"""
    if not value:
        return []
    data = value
    if isinstance(value, str):
        try:
            data = json.loads(value)
        except (TypeError, ValueError):
            data = []
    if not isinstance(data, (list, tuple)):
        return []
    return split_spec_input(list(data))[:MAX_SPECS]


def dump_spec_tags(specs: Iterable[str]) -> str:
    return json.dumps(list(specs)[:MAX_SPECS], ensure_ascii=False, separators=(",", ":"))


def apply_spec_tags(parsed: dict[str, Any] | None, specs: Any) -> dict[str, Any]:
    """把规格叠加到解析结果上（返回新 dict，不修改入参）。

    规格优先于文件名里解析出的同类信息：用户手动补 1080p 会覆盖原文件名里的 2160p。
    结果里带 `spec_fields`，供 `{release}` 模板把规格插到原发布信息的正确位置。
    """
    result = dict(parsed or {})
    spec_list = load_spec_tags(specs)
    if not spec_list:
        return result
    mapping, _detail = spec_mapping(spec_list)
    if not mapping:
        return result
    tag_texts = dict(result.get("tag_texts") or {})
    for field, value in mapping.items():
        result[field] = value
        tag_texts[field] = value
    result["tag_texts"] = tag_texts
    existing = result.get("spec_fields")
    merged = dict(existing) if isinstance(existing, dict) else {}
    merged.update(mapping)
    result["spec_fields"] = merged
    return result


def apply_item_specs(parsed: dict[str, Any] | None, row: dict[str, Any] | None) -> dict[str, Any]:
    """按条目行（含 spec_tags）叠加规格。"""
    if not row:
        return dict(parsed or {})
    return apply_spec_tags(parsed, row.get("spec_tags"))


def spec_summary(specs: Any) -> list[dict[str, str]]:
    """给接口返回用的分类明细。"""
    return spec_mapping(load_spec_tags(specs))[1]


def apply_specs_to_rows(rows: Iterable[dict[str, Any]], specs: Any) -> int:
    """给订阅归属到的条目追加规格，直接写库并同步传入的行，返回更新条数。"""
    added = split_spec_input(specs)
    if not added:
        return 0
    changed = 0
    for row in rows:
        existing = load_spec_tags(row.get("spec_tags"))
        merged = merge_specs(existing, added, "append")
        if merged == existing:
            continue
        stored = dump_spec_tags(merged) or None
        execute(
            "UPDATE items SET spec_tags=?, updated_at=? WHERE id=?",
            (stored, now(), row["id"]),
        )
        row["spec_tags"] = stored
        changed += 1
    return changed
