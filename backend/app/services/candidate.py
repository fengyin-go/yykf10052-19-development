"""轮换候选证书领域规则。

证书管理需要为交割/轮换申请提供“可交割候选”筛选：只承认已确认证书，
按证书类型、批准用途过滤，按有效期排序，并按证书编号去重；轮换提交时
再依据候选凭据核验当前实际生效的证书，候选资格失效时给出退回重查理由。

本模块只放纯领域规则，数据读写统一走 ``app.services.base.store``，
路由层不做业务判断。
"""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

from app.services import base as service_base

# 同一业务字段在历史数据/不同版本里可能出现的键名，规范名排在最前。
CERT_NO_FIELDS = ("证书编号", "候选编号", "证书号", "编号", "cert_no", "certificate_no")
TYPE_FIELDS = ("证书类型", "证书类别", "类型", "cert_type", "certificate_type")
USAGE_FIELDS = (
    "批准用途", "授权用途", "批准使用用途", "使用用途", "用途",
    "approved_usage", "usage", "purpose",
)
VALIDITY_FIELDS = (
    "有效期至", "有效期", "到期日期", "到期时间", "失效日期",
    "expires_at", "expiry_date", "expiry", "valid_until",
)
SOURCE_FIELDS = ("来源", "登记来源", "证书来源", "记录来源", "source", "origin")
CREDENTIAL_FIELDS = (
    "候选凭据", "采用凭据", "所用候选凭据", "实际候选凭据",
    "凭据编号", "凭据标识", "凭据版本", "凭据",
    "凭证编号", "凭证", "证书凭据", "凭据指纹",
    "credential_id", "credential", "credential_ref",
)
VERSION_FIELDS = ("版本", "版本号", "证书版本", "内容版本", "version", "revision")

ELIGIBLE_STATUS = "已确认"
DRAFT_STATUS = "草稿"
PENDING_STATUS = "待确认"
WITHDRAWN_STATUS = "已撤回"

# 候选资格失效原因码，便于测试与前端按码处理。
CODE_NOT_DELIVERABLE = "candidate_not_deliverable"
CODE_CREDENTIAL_CHANGED = "credential_changed"
CODE_VALIDITY_CHANGED = "validity_version_changed"
CODE_CANDIDATE_MISSING = "candidate_missing"


def text_of(row: dict[str, Any], fields: tuple[str, ...], default: str = "") -> str:
    """按候选键名顺序取第一个非空文本值。"""
    if not isinstance(row, dict):
        return default
    for key in fields:
        value = row.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    return default


def cert_no_of(row: dict[str, Any]) -> str:
    return text_of(row, CERT_NO_FIELDS)


def cert_type_of(row: dict[str, Any]) -> str:
    return text_of(row, TYPE_FIELDS)


def usage_of(row: dict[str, Any]) -> str:
    return text_of(row, USAGE_FIELDS)


def validity_of(row: dict[str, Any]) -> str:
    return text_of(row, VALIDITY_FIELDS)


def source_of(row: dict[str, Any]) -> str:
    return text_of(row, SOURCE_FIELDS)


def credential_of(row: dict[str, Any]) -> str:
    """候选凭据标识。

    优先使用登记时显式记录的凭据（凭据编号/候选凭据等）；
    若旧记录没有显式凭据，则用“证书编号@有效期”派生候选内容版本凭据，
    使补报新有效期造成的版本差异同样可被核验。
    """
    explicit = text_of(row, CREDENTIAL_FIELDS)
    if explicit:
        return explicit
    number = cert_no_of(row)
    validity = validity_of(row)
    if number:
        return f"{number}@{validity}" if validity else f"{number}@未知有效期"
    return f"row-{row.get('id', '?')}"


def norm(value: Any) -> str:
    return str(value if value is not None else "").strip()


def same_value(left: Any, right: Any) -> bool:
    return norm(left).casefold() == norm(right).casefold() and norm(left) != ""


def parse_validity(value: Any) -> date | None:
    """把常见日期写法解析为 date；无法解析时返回 None（按文本参与排序）。"""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    head = re.split(r"[T\s]", text, maxsplit=1)[0]
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%Y%m%d", "%Y年%m月%d日"):
        try:
            return datetime.strptime(head, fmt).date()
        except ValueError:
            continue
    match = re.match(r"^(\d{4})\D+(\d{1,2})\D+(\d{1,2})", head)
    if match:
        try:
            return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        except ValueError:
            return None
    return None


def is_deliverable(row: dict[str, Any]) -> bool:
    """只有“已确认”证书才能进入可交割候选；草稿/待确认/已撤回一律排除。"""
    return norm(row.get("status")) == ELIGIBLE_STATUS


def type_matches(row: dict[str, Any], wanted: Any) -> bool:
    wanted_text = norm(wanted)
    if not wanted_text:
        return True
    actual = cert_type_of(row)
    if not actual:
        return False
    return (
        wanted_text.casefold() in actual.casefold()
        or actual.casefold() in wanted_text.casefold()
    )


def usage_matches(row: dict[str, Any], wanted: Any) -> bool:
    """批准用途匹配：支持整串包含与分隔符枚举（如“交割、签名”）。"""
    wanted_text = norm(wanted)
    if not wanted_text:
        return True
    actual = usage_of(row)
    if not actual:
        return False
    if wanted_text.casefold() in actual.casefold() or actual.casefold() in wanted_text.casefold():
        return True
    tokens = [token for token in re.split(r"[,，、;；/|]+", actual) if token.strip()]
    return any(wanted_text.casefold() == token.strip().casefold() for token in tokens)


def keyword_matches(row: dict[str, Any], keyword: Any) -> bool:
    wanted = norm(keyword).casefold()
    if not wanted:
        return True
    haystack = " ".join(str(value) for value in row.values()).casefold()
    return wanted in haystack


def _version_rank(row: dict[str, Any]) -> int:
    raw = text_of(row, VERSION_FIELDS)
    match = re.search(r"\d+", raw)
    return int(match.group()) if match else 0


def canonical_rank(row: dict[str, Any]) -> tuple[int, date, int]:
    """同编号多条记录（不同来源/版本）时挑选当前有效记录的优先级。"""
    return (
        _version_rank(row),
        parse_validity(validity_of(row)) or date.min,
        int(row.get("id") or 0),
    )


def dedupe_by_cert_no(rows: list[dict[str, Any]]) -> list[tuple[str, dict[str, Any], list[dict[str, Any]]]]:
    """按证书编号归并，返回 ``(编号键, 规范记录, 同编号全部记录)``，保持首次出现顺序。"""
    groups: dict[str, list[dict[str, Any]]] = {}
    order: list[str] = []
    for row in rows:
        number = cert_no_of(row)
        key = number.casefold() if number else f"#row-id-{row.get('id', '?')}"
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(row)
    result: list[tuple[str, dict[str, Any], list[dict[str, Any]]]] = []
    for key in order:
        group = groups[key]
        canonical = max(group, key=canonical_rank)
        result.append((key, canonical, group))
    return result


def to_candidate(canonical: dict[str, Any], group: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """把规范证书记录投影成候选条目，并补齐候选编号/候选凭据等查询契约字段。"""
    item = dict(canonical)
    number = cert_no_of(canonical)
    if number:
        item["证书编号"] = number
        item["候选编号"] = number
    item["可交割"] = True
    item["候选凭据"] = credential_of(canonical)
    item["有效期至"] = validity_of(canonical)
    if source_of(canonical):
        item["来源"] = source_of(canonical)
    item["候选记录数"] = len(group) if group is not None else 1
    sources = sorted({source_of(row) for row in (group or [canonical]) if source_of(row)})
    item["来源清单"] = sources
    item["候选记录id"] = canonical.get("id")
    return item


def candidate_sort_key(item: dict[str, Any], sort_field: str | None = None) -> tuple[int, str, str]:
    """有效期升序键：可解析日期按日期、不可解析按文本，保证排序稳定且与 ISO 文本序一致。"""
    field = norm(sort_field) or "有效期至"
    if field in ("证书编号", "候选编号", "编号"):
        return (1, norm(item.get("候选编号") or item.get("证书编号")), str(item.get("id") or 0))
    if field in ("id", "id"):
        return (2, str(item.get("id") or 0), "")
    validity = item.get("有效期至")
    parsed = parse_validity(validity)
    number = norm(item.get("候选编号") or item.get("证书编号"))
    if parsed is not None:
        return (0, parsed.isoformat(), number)
    return (1, norm(validity), number)


def query_candidate_rows(
    *,
    cert_no: Any = None,
    cert_type: Any = None,
    usage: Any = None,
    keyword: Any = None,
    order: str = "asc",
    sort: str | None = None,
    include_draft: bool = False,
    as_of: Any = None,
    store: Any = None,
) -> list[dict[str, Any]]:
    """筛选、去重、排序后的完整候选列表（分页由服务层负责）。"""
    data_store = store or service_base.store
    rows = list(data_store.rows("certificate"))

    if not include_draft:
        rows = [row for row in rows if is_deliverable(row)]
    if norm(cert_no):
        rows = [row for row in rows if same_value(cert_no_of(row), cert_no)]
    rows = [row for row in rows if type_matches(row, cert_type)]
    rows = [row for row in rows if usage_matches(row, usage)]
    rows = [row for row in rows if keyword_matches(row, keyword)]

    if as_of:
        cutoff = parse_validity(as_of)
        if cutoff is not None:
            kept = []
            for row in rows:
                expiry = parse_validity(validity_of(row))
                if expiry is None or expiry >= cutoff:
                    kept.append(row)
            rows = kept

    candidates = [to_candidate(canonical, group) for _, canonical, group in dedupe_by_cert_no(rows)]
    candidates.sort(key=lambda item: candidate_sort_key(item, sort))
    if norm(order).lower() in ("desc", "descending", "倒序", "降序", "逆序"):
        candidates.reverse()
    return candidates


def _failure(code: str, reason: str, **extra: Any) -> dict[str, Any]:
    result = {"ok": False, "code": code, "reason": reason, "candidate": None}
    result.update(extra)
    return result


def evaluate_selected_candidate(
    *,
    cert_no: Any,
    pinned_credential: Any = None,
    pinned_validity: Any = None,
    usage: Any = None,
    cert_type: Any = None,
    store: Any = None,
) -> dict[str, Any]:
    """轮换提交/确认时核验“当时选中的候选”当前是否仍可用。

    核验顺序：编号匹配 → 已确认可交割 → 用途/类型匹配 → 候选凭据一致 →
    有效期版本一致。任何一环失败都返回带中文理由的失败结果，调用方据此
    保留“退回重查”原因，且不得把轮换落为已切换。
    """
    data_store = store or service_base.store
    number = norm(cert_no)
    if not number:
        return _failure(CODE_CANDIDATE_MISSING, "轮换缺少新证书号，无法核验候选证书，请重新筛选候选")

    rows = list(data_store.rows("certificate"))
    same_number = [row for row in rows if same_value(cert_no_of(row), number)]
    eligible = [row for row in same_number if is_deliverable(row)]
    if cert_type:
        eligible = [row for row in eligible if type_matches(row, cert_type)]
    if usage:
        eligible = [row for row in eligible if usage_matches(row, usage)]

    pin_credential = norm(pinned_credential)
    pin_validity = norm(pinned_validity)

    # 1) 显式候选凭据钉选：必须仍能找到同一凭据的有效记录。
    if pin_credential:
        credential_matched = [
            row for row in eligible
            if same_value(credential_of(row), pin_credential)
        ]
        if credential_matched:
            canonical = max(credential_matched, key=canonical_rank)
            candidate = to_candidate(
                canonical,
                [row for row in eligible if cert_no_of(row) == cert_no_of(canonical)],
            )
            current_validity = candidate["有效期至"]
            if pin_validity and current_validity and not same_value(pin_validity, current_validity):
                return _failure(
                    CODE_VALIDITY_CHANGED,
                    f"选中候选「{number}」的有效期与原候选版本不一致：登记时为「{pin_validity}」，"
                    f"当前补报为「{current_validity}」，候选资格失效，请退回重新筛选",
                    current_credential=candidate["候选凭据"],
                    current_validity=current_validity,
                    candidate=candidate,
                )
            return {"ok": True, "code": "matched", "reason": "", "candidate": candidate}

        current = None
        if eligible:
            _, canonical, group = dedupe_by_cert_no(eligible)[0]
            current = to_candidate(canonical, group)
        current_cred = current["候选凭据"] if current else "无已确认候选"
        current_valid = current["有效期至"] if current else ""
        statuses = sorted({norm(row.get("status")) for row in same_number if norm(row.get("status"))})
        detail = (
            f"当前生效凭据为「{current_cred}」"
            if current else f"该编号现有记录状态为「{'、'.join(statuses) or '无'}」"
        )
        return _failure(
            CODE_CREDENTIAL_CHANGED,
            f"选中候选「{number}」的候选凭据已失效：原选中凭据「{pin_credential}」，{detail}；"
            f"所选内容与当前候选来自不同版本，候选资格失效，请退回重新筛选",
            current_credential=current_cred,
            current_validity=current_valid,
            candidate=current,
        )

    # 2) 只钉了有效期版本（旧数据没有显式凭据）。
    if pin_validity:
        if not eligible:
            statuses = sorted({norm(row.get("status")) for row in same_number if norm(row.get("status"))})
            return _failure(
                CODE_NOT_DELIVERABLE,
                f"候选证书「{number}」已不具备可交割资格（当前状态：{'、'.join(statuses) or '无记录'}），"
                f"草稿证书不能进入可交割候选，请退回重新筛选",
            )
        _, canonical, group = dedupe_by_cert_no(eligible)[0]
        candidate = to_candidate(canonical, group)
        current_validity = candidate["有效期至"]
        if current_validity and not same_value(pin_validity, current_validity):
            return _failure(
                CODE_VALIDITY_CHANGED,
                f"选中候选「{number}」的有效期版本已变更：原有效期「{pin_validity}」，"
                f"当前有效期「{current_validity}」，候选资格失效，请退回重新筛选",
                current_credential=candidate["候选凭据"],
                current_validity=current_validity,
                candidate=candidate,
            )
        return {"ok": True, "code": "matched", "reason": "", "candidate": candidate}

    # 3) 未携带任何钉选信息：按编号解析当前唯一规范候选（兼容简单提交）。
    if not eligible:
        statuses = sorted({norm(row.get("status")) for row in same_number if norm(row.get("status"))})
        if not same_number:
            return _failure(
                CODE_CANDIDATE_MISSING,
                f"候选证书「{number}」不存在，无法确认实际可用证书，请退回重新筛选",
            )
        return _failure(
            CODE_NOT_DELIVERABLE,
            f"候选证书「{number}」没有已确认且符合批准用途的可交割记录"
            f"（当前状态：{'、'.join(statuses)}），草稿证书不能进入可交割候选，请退回重新筛选",
        )
    _, canonical, group = dedupe_by_cert_no(eligible)[0]
    return {"ok": True, "code": "current", "reason": "", "candidate": to_candidate(canonical, group)}
