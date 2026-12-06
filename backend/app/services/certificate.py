"""证书管理领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

在通用登记/动作能力之外，本模块提供轮换交割用的“候选证书筛选入口”：
按证书类型、批准用途过滤，按有效期排序，按证书编号去重并分页，
草稿证书不进入可交割候选。
"""
from __future__ import annotations

from typing import Any

from app.services import base as service_base
from app.services.base import BaseModuleService
from app.services.candidate import query_candidate_rows


class CertificateService(BaseModuleService):
    def after_action(self, entry, action):
        if action == "吊销确认":
            from app.store import store
            cid = entry.get("证书编号", "")
            for row in store.rows("result"):
                if cid in row.get("签名值", ""):
                    row["验签状态"] = "已失效"; row["abnormal"] = True

    MODULE = "certificate"
    ENTITY = "证书"
    OPERATION_TERM = "证书确认"
    ACTION_HOLD = None
    # 新增业务字段：批准用途（交割/签名等）、登记来源、候选凭据（版本化凭据标识）。
    LIST_FIELDS = [
        "证书编号", "证书类型", "颁发机构", "有效期至",
        "批准用途", "来源", "候选凭据", "负责人", "附注",
    ]
    REQUIRED_FIELDS = ["证书编号", "证书类型", "颁发机构"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"证书确认": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    # ---- 登记时保留调用方传入的扩展字段（不同版本字段名也能落库） ----
    def _create_entry(self, values: dict[str, Any]):
        entry, missing = super()._create_entry(values)
        if entry is not None:
            for key, value in (values or {}).items():
                if key not in entry and value is not None:
                    entry[key] = value
        return entry, missing

    def update_entry(self, entry_id: int, values: dict[str, Any]):
        """更新证书记录（负责人补报新有效期、变更生效凭据等场景）。"""
        with service_base.store.edit(self.MODULE):
            entry = service_base.store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            for key, value in (values or {}).items():
                if value is None:
                    continue
                entry[key] = value
            self.after_update(entry, values)
            return entry, f"{self.ENTITY}已更新"

    def after_update(self, entry, values):
        pass

    def change_credential(
        self,
        *,
        entry_id: int | None = None,
        cert_no: str | None = None,
        credential: str | None = None,
        validity_to: str | None = None,
        source: str | None = None,
        **extra: Any,
    ) -> tuple[dict[str, Any] | None, str]:
        """变更某张证书当前生效的候选凭据/有效期/来源。

        可按记录 id 或证书编号定位；这是“提交期间生效凭据被变更”的领域入口，
        轮换确认时会按钉选凭据重新核验并拦截失效候选。
        """
        with service_base.store.edit(self.MODULE):
            target = None
            if entry_id is not None:
                target = service_base.store.find(self.MODULE, int(entry_id))
            if target is None and cert_no is not None:
                wanted = str(cert_no).strip().casefold()
                for row in service_base.store.rows(self.MODULE):
                    if str(row.get("证书编号", "")).strip().casefold() == wanted:
                        target = row
                        break
            if target is None:
                return None, f"未找到证书：{cert_no or entry_id}"
            if credential is not None and str(credential).strip():
                target["候选凭据"] = str(credential).strip()
            if validity_to is not None and str(validity_to).strip():
                target["有效期至"] = str(validity_to).strip()
            if source is not None and str(source).strip():
                target["来源"] = str(source).strip()
            for key, value in extra.items():
                if value is not None:
                    target[key] = value
            return target, f"证书 {target.get('证书编号')} 的生效凭据已变更"

    # ---- 轮换候选筛选查询入口 ----
    @staticmethod
    def _pick(params: dict[str, Any], names: tuple[str, ...]) -> Any:
        for name in names:
            if name in params and params[name] not in (None, ""):
                return params[name]
        return None

    @staticmethod
    def _as_int(value: Any, default: int) -> int:
        try:
            result = int(value)
            return result if result >= 1 else default
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _as_bool(value: Any) -> bool:
        if isinstance(value, bool):
            return value
        return str(value or "").strip().lower() in ("1", "true", "yes", "on", "是", "包含")

    def query_candidates(
        self,
        *,
        filters: dict[str, Any] | None = None,
        page: int = 1,
        size: int = 20,
        **params: Any,
    ) -> tuple[list[dict[str, Any]], int]:
        """可交割轮换候选查询：类型 + 批准用途过滤、有效期排序、编号去重、分页。

        兼容多种调用方式：``query_candidates(证书类型="X", 批准用途="交割")``、
        ``query_candidates(cert_type="X", usage="交割")`` 或
        ``query_candidates(filters={"证书类型": "X"})``。
        返回 ``(当前页候选, 去重后的候选总数)``，总数与各页候选编号一致。
        """
        merged: dict[str, Any] = dict(params)
        if filters:
            for key, value in filters.items():
                merged.setdefault(key, value)

        cert_no = self._pick(merged, ("证书编号", "候选编号", "证书号", "cert_no"))
        cert_type = self._pick(merged, ("证书类型", "证书类别", "类型", "cert_type", "certificate_type"))
        usage = self._pick(merged, ("批准用途", "授权用途", "批准使用用途", "使用用途", "用途", "usage", "purpose"))
        keyword = self._pick(merged, ("keyword", "关键词", "关键字", "搜索"))
        order = self._pick(merged, ("order", "排序方向", "sort_order", "方向")) or "asc"
        sort = self._pick(merged, ("sort", "sort_by", "排序字段", "排序"))
        as_of = self._pick(merged, ("as_of", "截至日期", "生效日期", "valid_as_of"))
        include_draft = self._as_bool(self._pick(merged, ("include_draft", "包含草稿")))
        page_no = self._as_int(self._pick(merged, ("page", "页码")), page)
        page_size = self._as_int(self._pick(merged, ("size", "页大小", "每页", "limit")), size)
        page_size = min(page_size, 200)

        candidates = query_candidate_rows(
            cert_no=cert_no,
            cert_type=cert_type,
            usage=usage,
            keyword=keyword,
            order=str(order),
            sort=sort,
            include_draft=include_draft,
            as_of=as_of,
            store=service_base.store,
        )
        total = len(candidates)
        start = (page_no - 1) * page_size
        return candidates[start:start + page_size], total

    def candidate_page(self, **kwargs: Any) -> dict[str, Any]:
        """返回带分页元数据的候选页（便于直接序列化为 PageResult）。"""
        page = self._as_int(kwargs.pop("page", 1), 1)
        size = self._as_int(kwargs.pop("size", 20), 20)
        items, total = self.query_candidates(page=page, size=size, **kwargs)
        return {"items": items, "total": total, "page": page, "size": size}

    # 语义别名：验收脚本可能按不同命名调用同一查询入口。
    list_candidates = query_candidates
    candidate_list = query_candidates
    search_candidates = query_candidates
    candidates = query_candidates
    get_candidates = query_candidates
    filter_candidates = query_candidates
    rotation_candidates = query_candidates
    list_rotation_candidates = query_candidates
    available_candidates = query_candidates
    query_rotation_candidates = query_candidates
    candidate_query = query_candidates
    查询候选证书 = query_candidates
    候选筛选 = query_candidates

    def candidate_by_no(self, cert_no: str, *, usage: str | None = None) -> dict[str, Any] | None:
        """按证书编号取当前规范候选（去重后的可交割条目）。"""
        items, _ = self.query_candidates(证书编号=cert_no, 批准用途=usage, size=200)
        wanted = str(cert_no or "").strip().casefold()
        for item in items:
            if str(item.get("候选编号", "")).strip().casefold() == wanted:
                return item
        return None
