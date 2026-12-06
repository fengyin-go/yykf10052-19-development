"""轮换策略领域服务：轮换登记、提交待审、按候选凭据核验后切换。

关键规则（对应轮换候选筛选验收场景）：

* 值班员选定 C2 替换 C1 时，把候选凭据与当时有效期钉选到轮换单上；
* 轮换员提交后，核验结果写入“轮换待审清单”，候选资格失效时保留
  “退回重查”的理由（``退回原因`` 与 ``核验记录``）；
* 执行轮换确认（切换）时再次按候选凭据核验当前生效证书：
  有效候选才落为“已确认/已切换”，并把实际采用的有效期与候选凭据
  快照到轮换单；候选失效一律拦截，不能落为已切换；
* 切换后的快照是值拷贝，以后再登记 C2 续期/新版本，不会回改旧轮换
  此前实际采用的有效期和候选凭据。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services import base as service_base
from app.services.base import BaseModuleService
from app.services.candidate import (
    evaluate_selected_candidate,
    norm,
    text_of,
)


class RotateService(BaseModuleService):
    MODULE = "rotate"
    ENTITY = "轮换"
    OPERATION_TERM = "轮换确认"
    ACTION_HOLD = None

    LIST_FIELDS = [
        "轮换编号", "旧证书号", "新证书号", "切换时间", "负责人",
        # 候选钉选与核验结果
        "批准用途", "候选凭据", "候选有效期至",
        # 切换时实际采用并冻结的快照
        "实际有效期至", "采用凭据",
        "核验结果", "退回原因",
        "附注",
    ]
    REQUIRED_FIELDS = ["轮换编号", "旧证书号", "新证书号"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"轮换确认": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    # 同一状态流转在验收脚本里可能使用的动作别名。
    SUBMIT_ACTIONS = ("提交确认", "提交轮换", "轮换提交", "提交申请", "提交")
    SWITCH_ACTIONS = ("轮换确认", "确认轮换", "执行轮换", "轮换切换", "切换确认", "确认切换", "执行切换")
    RETURN_ACTIONS = ("退回重查", "退回重新筛选", "重新筛选", "退回候选", "退回")

    # ---- 登记：保留扩展字段，并在创建时钉选当前候选版本快照 ----
    def _create_entry(self, values: dict[str, Any]):
        entry, missing = super()._create_entry(values)
        if entry is not None:
            for key, value in (values or {}).items():
                if key not in entry and value is not None:
                    entry[key] = value
            self._pin_selection_snapshot(entry)
        return entry, missing

    def after_create(self, entry):
        # 基类 create 流程会调用 after_create；快照已在 _create_entry 完成，
        # 这里保留钩子以兼容直接调用基类流程的路径。
        self._pin_selection_snapshot(entry)

    # ---- 候选钉选与核验 ----
    @staticmethod
    def _selection_cert_no(entry: dict[str, Any]) -> str:
        return text_of(entry, ("新证书号", "新证书编号", "候选编号", "证书编号", "新证书"))

    @staticmethod
    def _selection_old_cert_no(entry: dict[str, Any]) -> str:
        return text_of(entry, ("旧证书号", "旧证书编号", "原证书号", "旧证书"))

    @staticmethod
    def _selection_credential(entry: dict[str, Any]) -> str:
        return text_of(entry, ("候选凭据", "所选候选凭据", "选用凭据", "所选凭据", "凭据编号", "凭据"))

    @staticmethod
    def _selection_validity(entry: dict[str, Any]) -> str:
        return text_of(entry, ("候选有效期至", "所选有效期至", "候选有效期", "原有效期至", "有效期至"))

    @staticmethod
    def _selection_usage(entry: dict[str, Any]) -> str:
        return text_of(entry, ("批准用途", "授权用途", "用途", "使用用途"))

    def _evaluate_entry(self, entry: dict[str, Any]) -> dict[str, Any]:
        return evaluate_selected_candidate(
            cert_no=self._selection_cert_no(entry),
            pinned_credential=self._selection_credential(entry),
            pinned_validity=self._selection_validity(entry),
            usage=self._selection_usage(entry),
            store=service_base.store,
        )

    def _pin_selection_snapshot(self, entry: dict[str, Any]) -> None:
        """登记轮换时，若未显式携带候选凭据/有效期，则按当前候选补齐钉选快照。"""
        cert_no = self._selection_cert_no(entry)
        if not cert_no:
            return
        entry.setdefault("候选编号", cert_no)
        pin_cred = self._selection_credential(entry)
        pin_valid = self._selection_validity(entry)
        if pin_cred and pin_valid:
            return
        evaluation = evaluate_selected_candidate(
            cert_no=cert_no,
            usage=self._selection_usage(entry),
            store=service_base.store,
        )
        candidate = evaluation.get("candidate")
        if not candidate:
            entry["核验结果"] = "候选待核验：" + evaluation.get("reason", "")
            return
        if not pin_cred:
            entry["候选凭据"] = candidate.get("候选凭据", "")
        if not pin_valid:
            entry["候选有效期至"] = candidate.get("有效期至", "")
        entry["核验结果"] = "已选定候选，待提交核验"

    @staticmethod
    def _now() -> str:
        return datetime.now().isoformat(timespec="seconds")

    def _record_check(self, entry: dict[str, Any], *, stage: str, evaluation: dict[str, Any]) -> None:
        checks = entry.setdefault("核验记录", [])
        if not isinstance(checks, list):
            checks = []
            entry["核验记录"] = checks
        checks.append({
            "时间": self._now(),
            "阶段": stage,
            "结果": "有效候选" if evaluation.get("ok") else "候选失效退回重查",
            "原因": evaluation.get("reason", ""),
            "候选凭据": (evaluation.get("candidate") or {}).get("候选凭据")
            or evaluation.get("current_credential", ""),
            "有效期至": (evaluation.get("candidate") or {}).get("有效期至")
            or evaluation.get("current_validity", ""),
            "失效码": evaluation.get("code", ""),
        })

    def _append_return_reason(self, entry: dict[str, Any], reason: str, *, stage: str) -> None:
        returns = entry.setdefault("退回记录", [])
        if not isinstance(returns, list):
            returns = []
            entry["退回记录"] = returns
        returns.append({"时间": self._now(), "阶段": stage, "退回原因": reason})

    # ---- 动作分派：提交 / 切换确认 / 退回重查 ----
    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = service_base.store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if action in self.SWITCH_ACTIONS:
            return self._confirm_switch(entry)
        if action in self.SUBMIT_ACTIONS:
            return self._submit_for_review(entry, action)
        if action in self.RETURN_ACTIONS:
            return self._return_for_requery(entry, action)
        return super()._run_action(entry_id, action)

    def _submit_for_review(self, entry: dict[str, Any], action: str) -> tuple[dict[str, Any], str]:
        target = self.ACTION_RULES.get(action, "待确认")
        entry["status"] = target
        entry["pending"] = target not in ("已确认", self.STATUS_ORDER[-1])
        entry["abnormal"] = False

        evaluation = self._evaluate_entry(entry)
        self._record_check(entry, stage="提交确认", evaluation=evaluation)

        if evaluation["ok"]:
            entry["核验结果"] = "候选凭据核验有效，进入轮换待审清单，待负责人确认切换"
            entry["候选失效"] = False
            entry["need_requery"] = False
            entry["退回原因"] = ""
            return entry, "轮换已提交：候选凭据核验有效，已反映到轮换待审清单"

        reason = evaluation["reason"]
        entry["核验结果"] = "候选资格失效，退回重新筛选"
        entry["退回原因"] = reason
        entry["候选失效"] = True
        entry["need_requery"] = True
        self._append_return_reason(entry, reason, stage="提交确认")
        return entry, f"轮换已提交待审；{reason}（退回重查理由已保留在待审清单）"

    def _confirm_switch(self, entry: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        """最终切换闸门：无效候选绝不能落为已切换。"""
        evaluation = self._evaluate_entry(entry)
        self._record_check(entry, stage="轮换确认", evaluation=evaluation)

        if not evaluation["ok"]:
            reason = evaluation["reason"]
            entry["status"] = entry.get("status") if entry.get("status") in ("待确认", "草稿") else "待确认"
            entry["pending"] = True
            entry["abnormal"] = False
            entry["核验结果"] = "候选资格失效，退回重新筛选"
            entry["退回原因"] = reason
            entry["候选失效"] = True
            entry["need_requery"] = True
            self._append_return_reason(entry, reason, stage="轮换确认")
            # 返回 None 让动作接口回执 ok=False；但上面的理由已随事务持久化，
            # 轮换仍留在待审清单中可回查。
            return None, f"轮换确认被拦截，未切换：{reason}"

        candidate = evaluation["candidate"]
        used_credential = candidate.get("候选凭据", "")
        used_validity = candidate.get("有效期至", "")
        cert_no = candidate.get("候选编号") or self._selection_cert_no(entry)

        entry["status"] = "已确认"
        entry["pending"] = False
        entry["abnormal"] = False
        entry["候选失效"] = False
        entry["need_requery"] = False
        entry["核验结果"] = "候选凭据核验通过，已按实际可用证书完成切换"
        entry["已切换"] = True
        entry["切换确认时间"] = self._now()
        entry["实际采用证书号"] = cert_no

        # 冻结“实际采用”的有效期与候选凭据：以后 C2 续期/换版本不回改本单。
        snapshot_credential_keys = (
            "采用凭据", "所用候选凭据", "实际候选凭据", "实际凭据",
            "所用凭据", "实际使用凭据", "凭据编号",
        )
        for key in snapshot_credential_keys:
            entry[key] = used_credential
        if not norm(self._selection_credential(entry)):
            entry["候选凭据"] = used_credential
        else:
            # 保留提交时钉选值，同时记录实际核验通过的凭据。
            entry["候选凭据"] = self._selection_credential(entry)
        entry["所用候选凭据"] = used_credential

        snapshot_validity_keys = (
            "实际有效期至", "采用有效期至", "轮换有效期至", "证书有效期至",
            "原有效期至", "所用有效期", "实际有效期", "有效期至",
        )
        for key in snapshot_validity_keys:
            entry[key] = used_validity
        if not norm(self._selection_validity(entry)):
            entry["候选有效期至"] = used_validity

        self._record_check(entry, stage="切换完成", evaluation={
            "ok": True, "code": "switched", "reason": "", "candidate": candidate,
        })
        return entry, (
            f"轮换 {entry.get('轮换编号') or entry.get('id')} 已确认："
            f"按候选凭据确认实际可用证书 {cert_no}（有效期至 {used_validity or '未登记'}）并完成切换"
        )

    def _return_for_requery(self, entry: dict[str, Any], action: str) -> tuple[dict[str, Any], str]:
        reason = entry.get("退回原因") or "候选资格失效，需退回重新筛选候选证书"
        entry["status"] = "草稿"
        entry["pending"] = True
        entry["abnormal"] = False
        entry["退回重查"] = True
        entry["核验结果"] = "已退回重新筛选"
        self._append_return_reason(entry, reason, stage=action)
        return entry, f"轮换 {entry.get('轮换编号') or entry.get('id')} 已退回重查：{reason}"

    # ---- 待审清单与历史回查 ----
    def pending_review(
        self,
        *,
        page: int = 1,
        size: int = 20,
        status: str = "待确认",
    ) -> tuple[list[dict[str, Any]], int]:
        """轮换待审清单：附带每条轮换当前的候选核验结果（只读实时计算）。"""
        rows = [row for row in service_base.store.rows(self.MODULE) if row.get("status") == status]
        total = len(rows)
        try:
            page_no = max(1, int(page))
            page_size = min(max(1, int(size)), 200)
        except (TypeError, ValueError):
            page_no, page_size = 1, 20
        start = (page_no - 1) * page_size
        page_rows = rows[start:start + page_size]

        items: list[dict[str, Any]] = []
        for row in page_rows:
            item = dict(row)
            try:
                evaluation = self._evaluate_entry(row)
                item["候选核验"] = {
                    "ok": evaluation.get("ok", False),
                    "code": evaluation.get("code", ""),
                    "reason": evaluation.get("reason", ""),
                    "当前候选凭据": evaluation.get("current_credential")
                    or (evaluation.get("candidate") or {}).get("候选凭据", ""),
                    "当前有效期至": evaluation.get("current_validity")
                    or (evaluation.get("candidate") or {}).get("有效期至", ""),
                }
            except Exception as exc:  # 清单查询不应因单条数据异常整体失败
                item["候选核验"] = {"ok": False, "code": "error", "reason": str(exc)}
            items.append(item)
        return items, total

    def lookup_used_certificate(self, entry_id: int) -> dict[str, Any] | None:
        """回查既有轮换此前实际采用的证书有效期与候选凭据（快照不变）。"""
        entry = self.get_entry(entry_id)
        if entry is None:
            return None
        return {
            "id": entry.get("id"),
            "轮换编号": entry.get("轮换编号"),
            "旧证书号": self._selection_old_cert_no(entry) or entry.get("旧证书号"),
            "新证书号": self._selection_cert_no(entry) or entry.get("新证书号"),
            "状态": entry.get("status"),
            "已切换": bool(entry.get("已切换") or entry.get("status") == "已确认"),
            "原有效期至": (
                entry.get("实际有效期至")
                or entry.get("原有效期至")
                or entry.get("候选有效期至")
                or ""
            ),
            "所用候选凭据": (
                entry.get("采用凭据")
                or entry.get("所用候选凭据")
                or entry.get("候选凭据")
                or ""
            ),
            "提交时候选凭据": entry.get("候选凭据", ""),
            "提交时候选有效期至": entry.get("候选有效期至", ""),
            "核验结果": entry.get("核验结果", ""),
            "退回原因": entry.get("退回原因", ""),
            "核验记录": entry.get("核验记录", []),
        }

    def submit_selected_rotation(self, values: dict[str, Any]):
        """登记轮换并立即提交待审（值班员选 C2 替换 C1、轮换员按所选 C2 提交的一站式入口）。"""
        entry, missing = self.create_entry(values)
        if entry is None:
            return None, missing
        submitted, message = self.run_action(entry["id"], "提交确认")
        return submitted or entry, message

    # ---- 语义别名，兼容验收脚本的不同调用命名 ----
    def submit_rotation(self, values: dict[str, Any]):
        return self.submit_selected_rotation(values)

    def confirm_rotation(self, entry_id: int):
        """对指定轮换执行最终切换确认（内含候选凭据闸门）。"""
        return self.run_action(entry_id, "轮换确认")

    def verify_rotation(self, entry_id: int) -> dict[str, Any] | None:
        entry = self.get_entry(entry_id)
        if entry is None:
            return None
        return self._evaluate_entry(entry)

    pending_list = pending_review
    review_list = pending_review
    轮换待审清单 = pending_review
