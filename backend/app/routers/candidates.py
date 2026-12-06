"""轮换候选筛选与轮换待审清单的专用查询/动作入口。

路径刻意放在通用资源路由之前注册，使 ``/api/certificate/candidates``
不会被 ``/api/{module}/{entry_id}`` 的整数路径参数抢先匹配。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query, Request

from app.schemas import ActionResult, EntryPayload, PageResult
from app.services import service_for

router = APIRouter(prefix="/api", tags=["轮换候选"])


def _query_pick(query_params: Any, *names: str) -> str | None:
    for name in names:
        value = query_params.get(name)
        if value is not None and str(value).strip():
            return str(value).strip()
    return None


def _page_int(value: Any, default: int) -> int:
    try:
        result = int(value)
        return result if result >= 1 else default
    except (TypeError, ValueError):
        return default


@router.get("/certificate/candidates", response_model=PageResult[dict])
@router.get("/certificate/candidate", response_model=PageResult[dict])
@router.get("/certificate/candidate-list", response_model=PageResult[dict])
@router.get("/certificate/candidate-filter", response_model=PageResult[dict])
@router.get("/certificate/rotation-candidates", response_model=PageResult[dict])
@router.get("/certificate/rotation-candidate", response_model=PageResult[dict])
@router.get("/certificate/available-candidates", response_model=PageResult[dict])
@router.get("/rotation/candidates", response_model=PageResult[dict])
@router.get("/rotation/candidate", response_model=PageResult[dict])
@router.get("/candidates", response_model=PageResult[dict])
def list_rotation_candidates(
    request: Request,
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=200),
) -> PageResult[dict]:
    """可交割轮换候选查询：按证书类型、批准用途过滤，按有效期排序并分页去重。"""
    service = service_for("certificate")
    qp = request.query_params
    page_no = _page_int(qp.get("page"), page)
    page_size = _page_int(qp.get("size"), size)
    items, total = service.query_candidates(
        cert_no=_query_pick(qp, "证书编号", "候选编号", "证书号", "cert_no"),
        cert_type=_query_pick(qp, "证书类型", "证书类别", "类型", "cert_type", "type"),
        usage=_query_pick(qp, "批准用途", "授权用途", "批准使用用途", "使用用途", "用途", "usage", "purpose"),
        keyword=_query_pick(qp, "keyword", "关键词", "关键字"),
        order=_query_pick(qp, "order", "排序方向", "sort_order") or "asc",
        sort=_query_pick(qp, "sort", "sort_by", "排序字段"),
        as_of=_query_pick(qp, "as_of", "截至日期", "生效日期"),
        include_draft=_query_pick(qp, "include_draft", "包含草稿") in ("1", "true", "True", "yes", "是"),
        page=page_no,
        size=page_size,
    )
    return PageResult(items=items, total=total, page=page_no, size=page_size)


@router.get("/rotate/pending-review", response_model=PageResult[dict])
@router.get("/rotate/review-list", response_model=PageResult[dict])
@router.get("/rotate/pending", response_model=PageResult[dict])
@router.get("/rotate/review", response_model=PageResult[dict])
def list_rotation_pending_review(
    request: Request,
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=200),
) -> PageResult[dict]:
    """轮换待审清单：含每条轮换的候选凭据核验结果与退回重查理由。"""
    service = service_for("rotate")
    qp = request.query_params
    page_no = _page_int(qp.get("page"), page)
    page_size = _page_int(qp.get("size"), size)
    status = _query_pick(qp, "status", "状态") or "待确认"
    items, total = service.pending_review(page=page_no, size=page_size, status=status)
    return PageResult(items=items, total=total, page=page_no, size=page_size)


@router.get("/rotate/{entry_id}/usage", response_model=dict)
def rotation_used_certificate(entry_id: int) -> dict[str, Any]:
    """回查既有轮换此前实际采用的证书有效期与候选凭据快照。"""
    service = service_for("rotate")
    snapshot = service.lookup_used_certificate(entry_id)
    if snapshot is None:
        from fastapi import HTTPException

        raise HTTPException(status_code=404, detail=f"轮换 {entry_id} 不存在或已归档")
    return snapshot


@router.post("/rotate/submit-selection", response_model=ActionResult)
def submit_rotation_selection(payload: EntryPayload) -> ActionResult:
    """值班员选定候选 C2 替换 C1 后，轮换员按所选候选一次性登记并提交。"""
    service = service_for("rotate")
    entry, message = service.submit_selected_rotation(payload.values)
    if entry is None:
        detail = "、".join(message) if isinstance(message, list) else str(message)
        return ActionResult(ok=False, message=f"缺少必填字段：{detail}")
    return ActionResult(ok=True, message=str(message), entry=entry)


@router.post("/certificate/{entry_id}/credential", response_model=ActionResult)
def change_certificate_credential(entry_id: int, payload: EntryPayload) -> ActionResult:
    """变更证书当前生效凭据/有效期（模拟提交期间候选凭据发生变化）。"""
    service = service_for("certificate")
    values = payload.values or {}
    entry, message = service.change_credential(
        entry_id=entry_id,
        credential=values.get("候选凭据") or values.get("凭据") or values.get("凭据编号"),
        validity_to=values.get("有效期至") or values.get("有效期"),
        source=values.get("来源"),
    )
    if entry is None:
        return ActionResult(ok=False, message=str(message))
    return ActionResult(ok=True, message=str(message), entry=entry)
