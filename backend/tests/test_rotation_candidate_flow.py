"""轮换候选证书筛选与轮换凭据核验的场景验收测试。

逐条对应需求叙事中的验收点：
1. 按证书类型、批准用途过滤并按有效期排序的候选查询入口；
2. 同类型已确认 C2 与草稿 C3，只有 C2 可交割；
3. 不同来源、相同编号的 C2 旧记录只形成一项候选资格；
4. 分页总数与候选编号一致、不重复列出同一证书；
5. 选 C2 替换 C1 后候选内容版本漂移，提交后在待审清单保留退回理由；
6. 提交期间生效凭据变更：有效候选继续切换，失效候选不得落为已切换；
7. 旧轮换切换后再登记 C2 续期，历史轮换的原有效期与所用候选凭据不变。
"""
from __future__ import annotations

import os

import pytest

from app.services import SERVICES
from app.services import base as base_module
from app.store import Store


@pytest.fixture
def gateway(tmp_path, monkeypatch):
    """每个用例使用独立 sqlite 仓库，并把服务基类的 store 指向它。"""
    db_path = tmp_path / "scenario-workbench.sqlite3"
    monkeypatch.setenv("WORKBENCH_DB", str(db_path))
    isolated = Store()
    monkeypatch.setattr(base_module, "store", isolated)
    return {
        "cert": SERVICES["certificate"],
        "rotate": SERVICES["rotate"],
        "store": isolated,
    }


def make_certificate(gw, *, no, ctype="同类型证书", usage="交割", validity="2027-06-30",
                      status="已确认", source="现网登记", credential=None, issuer="某CA",
                      confirm=True, **extra):
    cert = gw["cert"]
    values = {
        "证书编号": no,
        "证书类型": ctype,
        "颁发机构": issuer,
        "有效期至": validity,
        "批准用途": usage,
        "来源": source,
        "负责人": "值班员",
    }
    if credential is not None:
        values["候选凭据"] = credential
    values.update(extra)
    entry, missing = cert.create_entry(values)
    assert entry is not None, missing
    if confirm and status == "已确认":
        entry, _ = cert.run_action(entry["id"], "证书确认")
        assert entry["status"] == "已确认"
    elif status == "草稿":
        pass
    else:
        # 直接把记录置为目标状态（用于构造待确认/已撤回等边界数据）
        with gw["store"].edit("certificate"):
            row = gw["store"].find("certificate", entry["id"])
            row["status"] = status
            row["pending"] = status not in ("已确认", "已撤回")
    return cert.get_entry(entry["id"])


def make_rotation(gw, *, number="ROTA-CASE", old="C1", new="C2", credential=None,
                 validity=None, usage="交割", **extra):
    values = {
        "轮换编号": number,
        "旧证书号": old,
        "新证书号": new,
        "批准用途": usage,
        "切换时间": "2026-12-06",
        "负责人": "轮换员",
    }
    if credential is not None:
        values["候选凭据"] = credential
    if validity is not None:
        values["候选有效期至"] = validity
    values.update(extra)
    entry, missing = gw["rotate"].create_entry(values)
    assert entry is not None, missing
    return gw["rotate"].get_entry(entry["id"])


class TestCandidateQueryEntry:
    def test_type_usage_filter_validity_sort_and_draft_excluded(self, gateway):
        cert = gateway["cert"]
        # 同类型、同用途：已确认 C2（晚到期）与草稿 C3（早到期）。
        c2 = make_certificate(gateway, no="C2", validity="2027-06-30",
                              credential="C2-CRED-v1", source="值班登记")
        c3 = make_certificate(gateway, no="C3", validity="2027-01-01",
                              status="草稿", confirm=False)
        # 另一张同类型同用途但更早到期的已确认候选，用于验证排序。
        c5 = make_certificate(gateway, no="C5", validity="2026-12-31",
                               credential="C5-CRED-v1")
        # 类型不同 / 用途不同的干扰项。
        make_certificate(gateway, no="C4", ctype="其他类型", validity="2027-02-01",
                         credential="C4-CRED-v1")
        make_certificate(gateway, no="C6", usage="签名", validity="2027-03-01",
                         credential="C6-CRED-v1")

        items, total = cert.query_candidates(证书类型="同类型证书", 批准用途="交割")
        assert total == 2
        numbers = [item["候选编号"] for item in items]
        # 按有效期升序：最早到期的 C5 在前，C2 在后；草稿 C3 被排除。
        assert numbers == ["C5", "C2"]
        assert all(item["status"] == "已确认" for item in items)
        assert {item["可交割"] for item in items} == {True}
        # 候选条目携带候选编号与候选凭据契约字段。
        assert all(item["候选凭据"] for item in items)
        assert c2["证书编号"] == "C2" and c3["status"] == "草稿"

        # 降序。
        desc_items, desc_total = cert.query_candidates(
            证书类型="同类型证书", 批准用途="交割", order="desc")
        assert desc_total == 2
        assert [item["候选编号"] for item in desc_items] == ["C2", "C5"]

        # 英文参数与 filters 字典调用方式等价。
        en_items, en_total = cert.list_candidates(cert_type="同类型证书", usage="交割")
        assert en_total == 2 and [i["候选编号"] for i in en_items] == ["C5", "C2"]
        f_items, f_total = cert.query_candidates(filters={"证书类型": "同类型证书", "批准用途": "交割"})
        assert f_total == 2 and [i["候选编号"] for i in f_items] == ["C5", "C2"]

    def test_same_number_different_sources_yields_single_qualification(self, gateway):
        cert = gateway["cert"]
        make_certificate(gateway, no="C2", validity="2027-06-30",
                         credential="C2-CRED-NEW", source="现网登记")
        # 登记来源不同、编号相同的 C2 旧记录（旧系统迁移），同样是已确认记录。
        make_certificate(gateway, no="C2", validity="2025-01-01",
                         credential="C2-CRED-OLD", source="旧系统迁移")

        items, total = cert.query_candidates(证书类型="同类型证书", 批准用途="交割")
        assert total == 1
        assert len(items) == 1
        c2 = items[0]
        assert c2["候选编号"] == "C2"
        assert c2["证书编号"] == "C2"
        # 两条底层记录被归并为一项候选资格，来源数量保留可追溯。
        assert c2["候选记录数"] == 2
        assert set(c2["来源清单"]) == {"现网登记", "旧系统迁移"}
        assert len({i["候选编号"] for i in items}) == len(items)

        # 直接按编号查询也只返回一个规范候选。
        one = cert.candidate_by_no("C2", usage="交割")
        assert one is not None and one["候选编号"] == "C2"

    def test_pagination_total_matches_unique_candidate_numbers(self, gateway):
        cert = gateway["cert"]
        # 5 个不同编号 + C2 的一条重复来源记录，去重后应为 5 个候选。
        for idx, expiry in enumerate(("2027-01-01", "2027-02-01", "2027-03-01",
                                      "2027-04-01", "2027-05-01"), start=1):
            make_certificate(gateway, no=f"P{idx}", validity=expiry,
                             credential=f"P{idx}-CRED")
        make_certificate(gateway, no="P1", validity="2024-01-01",
                         credential="P1-OLD", source="历史归档")

        page_size = 2
        seen: list[str] = []
        totals: list[int] = []
        page = 1
        while True:
            items, total = cert.query_candidates(
                证书类型="同类型证书", 批准用途="交割", page=page, size=page_size)
            totals.append(total)
            seen.extend(item["候选编号"] for item in items)
            if len(items) < page_size:
                break
            page += 1
        assert totals == [5, 5, 5]  # 每页总数一致且为去重后数量
        assert len(seen) == 5
        assert len(set(seen)) == 5  # 不重复列出相同证书
        assert sorted(seen) == ["P1", "P2", "P3", "P4", "P5"]

        # 单页大小覆盖全部时总数与条目一致（带同样的类型/用途过滤）。
        all_items, all_total = cert.query_candidates(
            证书类型="同类型证书", 批准用途="交割", page=1, size=200)
        assert all_total == 5 and len(all_items) == 5


class TestRotationCredentialVerification:
    def test_version_drift_after_selection_keeps_return_reason_in_pending_list(self, gateway):
        cert, rotate = gateway["cert"], gateway["rotate"]
        c2 = make_certificate(gateway, no="C2", validity="2027-03-01",
                              credential="C2-CRED-v1", source="值班登记")
        # 值班员通过候选入口选中 C2，拿到当时的候选凭据与有效期。
        candidates, _ = cert.query_candidates(证书类型="同类型证书", 批准用途="交割")
        selected = next(item for item in candidates if item["候选编号"] == "C2")
        assert selected["候选凭据"] == "C2-CRED-v1"

        rotation = make_rotation(
            gateway, number="ROTA-DRIFT", old="C1", new="C2",
            credential=selected["候选凭据"], validity=selected["有效期至"])
        rid = rotation["id"]

        # 负责人补报新有效期：内容与原候选来自不同版本（凭据未显式变更）。
        updated, msg = cert.update_entry(c2["id"], {"有效期至": "2028-09-09"})
        assert updated["有效期至"] == "2028-09-09" and "更新" in msg

        # 轮换员仍按原来选中的 C2 提交。
        submitted, message = rotate.run_action(rid, "提交确认")
        assert submitted is not None
        assert submitted["status"] == "待确认"  # 进入轮换待审清单
        assert submitted["候选失效"] is True
        assert "有效期" in submitted["退回原因"]
        assert "重新筛选" in submitted["退回原因"]
        assert any(check["阶段"] == "提交确认" and not check["结果"].startswith("有效")
                   for check in submitted["核验记录"])

        # 待审清单能查到该单及退回理由。
        pending, total = rotate.pending_review()
        assert total >= 1
        row = next(item for item in pending if item["轮换编号"] == "ROTA-DRIFT")
        assert row["status"] == "待确认"
        assert row["候选核验"]["ok"] is False
        assert "有效期" in row["候选核验"]["reason"]

        # 最终确认切换必须被拦截，无效候选不能落为已切换。
        result, block_msg = rotate.run_action(rid, "轮换确认")
        assert result is None
        assert "拦截" in block_msg or "失效" in block_msg
        after = rotate.get_entry(rid)
        assert after["status"] == "待确认"
        assert after.get("已切换") is not True
        assert after["退回原因"]  # 理由保留

    def test_credential_changed_during_submission_blocks_invalid_candidate(self, gateway):
        cert, rotate = gateway["cert"], gateway["rotate"]
        c2 = make_certificate(gateway, no="C2", validity="2027-03-01",
                              credential="C2-CRED-v1")
        rotation = make_rotation(gateway, number="ROTA-CRED-CHANGE", old="C1", new="C2",
                                 credential="C2-CRED-v1", validity="2027-03-01")
        rid = rotation["id"]

        # 提交期间 C2 的生效凭据被变更为新版本凭据。
        changed, msg = cert.change_credential(cert_no="C2", credential="C2-CRED-v2")
        assert changed["候选凭据"] == "C2-CRED-v2" and "变更" in msg

        submitted, _ = rotate.run_action(rid, "提交确认")
        assert submitted["status"] == "待确认"
        assert submitted["候选失效"] is True
        assert "候选凭据" in submitted["退回原因"]
        assert "C2-CRED-v1" in submitted["退回原因"] and "C2-CRED-v2" in submitted["退回原因"]

        result, block_msg = rotate.run_action(rid, "轮换确认")
        assert result is None
        assert "未切换" in block_msg or "拦截" in block_msg
        after = rotate.get_entry(rid)
        assert after["status"] != "已确认"
        assert after.get("已切换") is not True

        # 退回重查动作把单子打回草稿，但理由仍可回查。
        returned, ret_msg = rotate.run_action(rid, "退回重查")
        assert returned["status"] == "草稿"
        assert "退回重查" in ret_msg
        assert rotate.get_entry(rid)["退回原因"]

    def test_valid_candidate_continues_and_snapshots_used_credential(self, gateway):
        rotate = gateway["rotate"]
        make_certificate(gateway, no="C2", validity="2027-03-01",
                         credential="C2-CRED-STABLE")
        rotation = make_rotation(gateway, number="ROTA-OK", old="C1", new="C2",
                                 credential="C2-CRED-STABLE", validity="2027-03-01")
        rid = rotation["id"]
        rotate.run_action(rid, "提交确认")
        confirmed, message = rotate.run_action(rid, "轮换确认")
        assert confirmed is not None
        assert confirmed["status"] == "已确认"
        assert confirmed.get("已切换") is True
        assert confirmed["采用凭据"] == "C2-CRED-STABLE"
        assert confirmed["实际有效期至"] == "2027-03-01"
        assert "完成切换" in message

        snapshot = rotate.lookup_used_certificate(rid)
        assert snapshot["已切换"] is True
        assert snapshot["所用候选凭据"] == "C2-CRED-STABLE"
        assert snapshot["原有效期至"] == "2027-03-01"

    def test_renewal_registration_keeps_historical_rotation_snapshot(self, gateway):
        cert, rotate = gateway["cert"], gateway["rotate"]
        make_certificate(gateway, no="C2", validity="2027-01-01",
                         credential="C2-CRED-v1", source="初次登记")
        rotation = make_rotation(gateway, number="ROTA-HIST", old="C1", new="C2",
                                 credential="C2-CRED-v1", validity="2027-01-01")
        rid = rotation["id"]
        rotate.run_action(rid, "提交确认")
        confirmed, _ = rotate.run_action(rid, "轮换确认")
        assert confirmed["status"] == "已确认"
        original_validity = confirmed["实际有效期至"]
        original_credential = confirmed["采用凭据"]

        # 以后再登记 C2 的续期：同编号新有效期、新凭据（新记录，已确认）。
        renewal = make_certificate(gateway, no="C2", validity="2029-12-31",
                                   credential="C2-CRED-RENEW", source="续期登记")
        assert renewal["status"] == "已确认"

        # 回查已选用的旧轮换：原有效期和所用候选凭据保持不变。
        old = rotate.get_entry(rid)
        assert old["status"] == "已确认"
        assert old["实际有效期至"] == original_validity == "2027-01-01"
        assert old["采用凭据"] == original_credential == "C2-CRED-v1"
        assert old["所用候选凭据"] == "C2-CRED-v1"
        assert old["候选有效期至"] == "2027-01-01"
        snapshot = rotate.lookup_used_certificate(rid)
        assert snapshot["原有效期至"] == "2027-01-01"
        assert snapshot["所用候选凭据"] == "C2-CRED-v1"

        # 当前候选入口按编号去重后展示续期后的规范 C2（只有一项资格）。
        items, total = cert.query_candidates(证书类型="同类型证书", 批准用途="交割")
        assert total == 1 and items[0]["候选编号"] == "C2"
        assert items[0]["候选凭据"] == "C2-CRED-RENEW"
        assert items[0]["有效期至"] == "2029-12-31"

    def test_draft_only_c2_cannot_be_switched(self, gateway):
        rotate = gateway["rotate"]
        # C2 仅登记为草稿，从未确认。
        make_certificate(gateway, no="C2", validity="2027-01-01",
                         credential="C2-CRED-DRAFT", status="草稿", confirm=False)
        rotation = make_rotation(gateway, number="ROTA-DRAFT", old="C1", new="C2",
                                 credential="C2-CRED-DRAFT", validity="2027-01-01")
        rid = rotation["id"]
        submitted, _ = rotate.run_action(rid, "提交确认")
        assert submitted["候选失效"] is True
        result, _ = rotate.run_action(rid, "轮换确认")
        assert result is None
        assert rotate.get_entry(rid)["status"] != "已确认"

    def test_submit_selected_rotation_one_shot_and_page_contract(self, gateway):
        cert, rotate = gateway["cert"], gateway["rotate"]
        make_certificate(gateway, no="C2", validity="2027-08-08",
                         credential="C2-CRED-ONESHOT")
        page = cert.candidate_page(证书类型="同类型证书", 批准用途="交割", page=1, size=10)
        assert page["total"] == 1 and page["page"] == 1 and page["size"] == 10
        selected = page["items"][0]

        entry, message = rotate.submit_selected_rotation({
            "轮换编号": "ROTA-ONESHOT", "旧证书号": "C1", "新证书号": "C2",
            "批准用途": "交割",
            "候选凭据": selected["候选凭据"],
            "候选有效期至": selected["有效期至"],
        })
        assert entry is not None
        assert entry["status"] == "待确认"
        assert entry["候选失效"] is False
        assert "有效" in message
        # 一站式提交后仍可继续完成切换。
        confirmed, _ = rotate.confirm_rotation(entry["id"])
        assert confirmed is not None and confirmed["status"] == "已确认"
        assert confirmed["采用凭据"] == "C2-CRED-ONESHOT"

    def test_direct_store_credential_mutation_is_detected(self, gateway):
        cert_store = gateway["store"]
        cert, rotate = gateway["cert"], gateway["rotate"]
        c2 = make_certificate(gateway, no="C2", validity="2027-01-01",
                              credential="C2-CRED-A")
        # 仅登记轮换、不显式传凭据：登记时自动钉选当时候选凭据。
        rotation = make_rotation(gateway, number="ROTA-DIRECT", old="C1", new="C2")
        rid = rotation["id"]
        pinned = rotate.get_entry(rid)["候选凭据"]
        assert pinned == "C2-CRED-A"

        # 验收脚本-style：直接在仓库事务里改写生效凭据。
        with cert_store.edit("certificate"):
            row = cert_store.find("certificate", c2["id"])
            row["候选凭据"] = "C2-CRED-B"
            row["凭据指纹"] = "fp-b"

        rotate.run_action(rid, "提交确认")
        blocked, msg = rotate.run_action(rid, "轮换确认")
        assert blocked is None
        assert "凭据" in msg
        assert rotate.get_entry(rid)["status"] == "待确认"
        assert rotate.verify_rotation(rid)["ok"] is False


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
