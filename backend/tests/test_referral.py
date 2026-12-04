"""分拣转介回执：首页反馈 -> 咨询登记 的转介、幂等、乱序同步与办理历史。"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture(autouse=True)
def isolated_env(tmp_path, monkeypatch):
    """每个测试使用独立的工作台仓库与首页反馈库，并重新导入 app 包。"""
    monkeypatch.setenv("WORKBENCH_DB", str(tmp_path / "workbench.sqlite3"))
    monkeypatch.setenv("TRIAGE_DB", str(tmp_path / "triage.sqlite3"))
    for mod in [k for k in list(sys.modules) if k == "app" or k.startswith("app.")]:
        del sys.modules[mod]
    yield


def seed_desk_feedback(
    feedback_id: int,
    *,
    text: str = "登录页面收不到验证码",
    suggested: str | None = "账户登录",
    reviewed: str | None = None,
    created_at: str = "2026-12-04 09:00:00",
    reviewed_at: str | None = None,
) -> None:
    from app import triage_db

    with triage_db.connect() as db:
        db.execute(
            "INSERT INTO feedback(id,text,suggested,score,example,reviewed,"
            "created_at,reviewed_at) VALUES (?,?,?,?,?,?,?,?)",
            (
                feedback_id,
                text,
                suggested,
                0.42,
                "换了手机号以后登录收不到验证码",
                reviewed,
                created_at,
                reviewed_at or ("2026-12-04 10:00:00" if reviewed else None),
            ),
        )


def test_seed_modules_remain_eighteen():
    from app.store import store

    assert len(store.module_names()) == 18
    assert "inquiry" in store.module_names()


class TestReferralCreation:

    def test_model_only_referral_creates_q801_and_keeps_source(self):
        from app.services.referral import ReferralService
        from app.store import store

        seed_desk_feedback(19)
        svc = ReferralService()
        receipt, created = svc.create_referral(19)

        assert created is True
        assert receipt["回执编号"] == "FJ-0001"
        assert receipt["咨询编号"] == "Q801"
        assert receipt["来源反馈id"] == 19
        assert receipt["feedback_id"] == 19
        assert receipt["原话"] == "登录页面收不到验证码"
        assert receipt["机器主题"] == "账户登录"
        assert receipt["人工标签"] is None
        # 转介当时实际接收的主题是机器建议，但必须标注来源与待复核状态。
        assert receipt["接待主题"] == "账户登录"
        assert receipt["接收主题来源"] == "机器建议"
        assert receipt["status"] == "待复核"
        assert "不等于坐席已确认" in receipt["主题确认状态"]

        inquiry = store.find("inquiry", receipt["咨询id"])
        assert inquiry is not None
        assert inquiry["登记编号"] == "Q801"
        assert inquiry["咨询内容"] == "登录页面收不到验证码"
        assert inquiry["咨询渠道"] == "首页分拣转介"
        assert inquiry["来源反馈id"] == 19
        assert inquiry["status"] == "待确认"

        # 仅含模型建议的材料进入人工复核队列。
        reviews = [
            r for r in store.rows("human_review") if r.get("来源反馈id") == 19
        ]
        assert len(reviews) == 1
        assert reviews[0]["status"] == "草稿" and reviews[0]["pending"] is True

        # 机器主题同步进意图预测，便于继续分流。
        preds = [
            r for r in store.rows("intent_predict") if r.get("来源反馈id") == 19
        ]
        assert len(preds) == 1
        assert preds[0]["预测分类"] == "账户登录"
        assert preds[0]["咨询编号"] == "Q801"

        # 首张事件是转介接收，带反馈时间。
        first = receipt["事件历史"][0]
        assert first["类型"] == "转介接收"
        assert first["主题"] == "账户登录"
        assert receipt["反馈时间"] == "2026-12-04 09:00:00"

    def test_resend_by_original_receipt_is_idempotent(self):
        from app.services.referral import ReferralService
        from app.store import store

        seed_desk_feedback(19)
        svc = ReferralService()
        first, created_first = svc.create_referral(19)
        second, created_second = svc.create_referral(19)

        assert created_first is True
        assert created_second is False
        assert second["id"] == first["id"]
        assert second["咨询编号"] == "Q801"
        assert len(store.rows("triage_referral")) == 1
        q801 = [r for r in store.rows("inquiry") if r.get("登记编号") == "Q801"]
        assert len(q801) == 1

    def test_correction_before_referral_is_carried_as_manual_label(self):
        from app.services.referral import ReferralService

        seed_desk_feedback(
            20,
            text="账号疑似被盗异地登录提醒",
            suggested="账户登录",
            reviewed="账户安全",
            created_at="2026-12-04 10:00:00",
            reviewed_at="2026-12-04 10:05:00",
        )
        receipt, created = ReferralService().create_referral(20)
        assert created is True
        assert receipt["咨询编号"] == "Q801"
        assert receipt["接待主题"] == "账户安全"
        assert receipt["接收主题来源"] == "首页人工标签"
        assert receipt["人工标签"] == "账户安全"
        assert receipt["更正记录"] == []
        assert receipt["status"] == "待核实"

    def test_referral_for_missing_feedback_raises_not_found(self):
        from app.services.referral import ReferralService, ReferralNotFound

        with pytest.raises(ReferralNotFound):
            ReferralService().create_referral(999)


class TestOutOfOrderSyncAndHistory:

    def test_later_correction_is_separate_pending_record(self):
        from app.services.referral import ReferralService
        from app import triage_db

        seed_desk_feedback(19)
        svc = ReferralService()
        receipt, _ = svc.create_referral(19)
        assert receipt["接待主题"] == "账户登录"

        triage_db.save_review(19, "账户安全")
        synced = svc.sync_from_feedback(19, reason="值班员更正")

        assert synced["status"] == "待处理更正"
        assert synced["人工标签"] == "账户安全"
        assert len(synced["更正记录"]) == 1
        correction = synced["更正记录"][0]
        assert correction["原主题"] == "账户登录"
        assert correction["新主题"] == "账户安全"
        assert correction["办理状态"] == "待办理"
        assert correction["event_id"] in [
            e.get("event_id") for e in synced["事件历史"]
        ]

        # 转介当时实际接收的主题快照不被后续更正改写。
        assert synced["接待主题"] == "账户登录"
        assert synced["当前主题"] == "账户登录"

        # 再次同步且标签未变，不重复追加记录。
        again = svc.sync_from_feedback(19)
        assert len(again["更正记录"]) == 1
        assert len([e for e in again["事件历史"] if e["类型"] == "首页标签更正"]) == 1

    def test_workbench_manual_confirmation_kept_and_sync_remains_separate(self):
        from app.services.referral import ReferralService
        from app.services.inquiry import InquiryService
        from app import triage_db
        from app.store import store

        seed_desk_feedback(19)
        svc = ReferralService()
        receipt, _ = svc.create_referral(19)
        inquiry_id = receipt["咨询id"]

        # 工作台先已有一项人工确认（坐席在咨询登记执行「登记咨询」）。
        updated_inquiry, msg = InquiryService().run_action(inquiry_id, "登记咨询")
        assert updated_inquiry is not None
        assert "已登记咨询" in msg

        after_confirm = svc.get_receipt(receipt["id"])
        manual_events = [
            e for e in after_confirm["事件历史"] if e["类型"] == "工作台人工确认"
        ]
        assert len(manual_events) == 1
        assert manual_events[0]["主题"] == "账户登录"
        assert manual_events[0]["关联动作"] == "登记咨询"

        # 随后首页更正才同步到达。
        triage_db.save_review(19, "账户安全")
        synced = svc.sync_from_feedback(19)

        history = synced["事件历史"]
        types_topics = [(e["类型"], e.get("主题")) for e in history]
        assert ("工作台人工确认", "账户登录") in types_topics
        assert ("首页标签更正", "账户安全") in types_topics

        # 旧的人工确认没有被改写成账户安全，也没有被当成已办理该更正。
        manual = next(e for e in history if e["类型"] == "工作台人工确认")
        assert manual["主题"] == "账户登录"
        correction_event = next(e for e in history if e["类型"] == "首页标签更正")
        assert correction_event["办理状态"] == "待办理"
        assert synced["更正记录"][0]["办理状态"] == "待办理"

        # 咨询自己的办理历史同时保留了人工确认来历。
        inquiry = store.find("inquiry", inquiry_id)
        inquiry_events = [e["类型"] for e in inquiry.get("办理历史", [])]
        assert "转介接收" in inquiry_events
        assert "工作台人工确认" in inquiry_events

    def test_handle_correction_marks_it_handled_by_consultation(self):
        from app.services.referral import ReferralService
        from app import triage_db
        from app.store import store

        seed_desk_feedback(19)
        svc = ReferralService()
        receipt, _ = svc.create_referral(19)
        triage_db.save_review(19, "账户安全")
        synced = svc.sync_from_feedback(19)
        event_id = synced["更正记录"][0]["event_id"]

        handled = svc.handle_correction(
            receipt["id"], event_id, "apply", operator="坐席小王"
        )
        assert handled["status"] == "已确认"
        assert handled["当前主题"] == "账户安全"
        correction = handled["更正记录"][0]
        assert correction["办理状态"] == "已办理"
        assert correction["办理人"] == "坐席小王"
        assert any(e["类型"] == "更正办理" for e in handled["事件历史"])

        inquiry = store.find("inquiry", receipt["咨询id"])
        assert inquiry["当前主题"] == "账户安全"
        assert any(e["类型"] == "更正办理" for e in inquiry.get("办理历史", []))

        # 同一更正不能重复办理。
        from app.services.referral import ReferralError

        with pytest.raises(ReferralError):
            svc.handle_correction(receipt["id"], event_id, "apply")

    def test_ignore_correction_keeps_current_topic(self):
        from app.services.referral import ReferralService
        from app import triage_db

        seed_desk_feedback(19)
        svc = ReferralService()
        receipt, _ = svc.create_referral(19)
        triage_db.save_review(19, "账户安全")
        synced = svc.sync_from_feedback(19)
        event_id = synced["更正记录"][0]["event_id"]

        handled = svc.handle_correction(receipt["id"], event_id, "ignore")
        assert handled["更正记录"][0]["办理状态"] == "已忽略"
        assert handled["当前主题"] == "账户登录"
        assert handled["status"] == "已确认"

    def test_explicit_confirm_topic_records_event(self):
        from app.services.referral import ReferralService

        seed_desk_feedback(19)
        svc = ReferralService()
        receipt, _ = svc.create_referral(19)
        updated = svc.confirm_topic(receipt["id"], "账户安全", operator="值班坐席")
        assert updated["当前主题"] == "账户安全"
        assert updated["status"] == "已确认"
        assert updated["事件历史"][-1]["类型"] == "工作台人工确认"

        with pytest.raises(Exception):
            svc.confirm_topic(receipt["id"], "")


class TestReferralHttpApi:

    def test_full_flow_over_http(self):
        from fastapi.testclient import TestClient
        from app.main import app
        from app import triage_db

        client = TestClient(app)
        seed_desk_feedback(19)

        # 发起转介 -> Q801
        resp = client.post("/api/triage/19/referral")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["created"] is True
        assert body["receipt"]["咨询编号"] == "Q801"
        receipt_id = body["receipt"]["id"]

        # 重复发出只生成一个咨询号
        again = client.post("/api/triage/19/referral").json()
        assert again["created"] is False
        assert again["receipt"]["咨询编号"] == "Q801"

        # 首页 recent 能读到接收号
        recent = client.get("/api/triage/recent").json()
        row19 = next(i for i in recent["items"] if i["id"] == 19)
        assert row19["referral"]["咨询编号"] == "Q801"

        # 值班员更正后，review 接口自动同步
        review = client.post(
            "/api/triage/19/review", json={"label": "账户安全"}
        ).json()
        assert review["referral"]["回执状态"] == "待处理更正"

        # 工作台拉取回执，能核对实际接收主题与反馈时间
        listing = client.get("/api/triage/referrals").json()
        assert listing["total"] == 1
        rcpt = listing["items"][0]
        assert rcpt["反馈时间"] == "2026-12-04 09:00:00"
        assert rcpt["接待主题"] == "账户登录"
        assert rcpt["更正记录"][0]["新主题"] == "账户安全"

        # 手动同步接口幂等
        sync = client.post(f"/api/triage/referrals/{receipt_id}/sync").json()
        assert sync["ok"] is True

        # 坐席确认接待主题（确认动作独立留痕；此时更正仍需单独办理）
        confirm = client.post(
            f"/api/triage/referrals/{receipt_id}/confirm",
            json={"topic": "账户安全", "operator": "坐席阿明"},
        )
        assert confirm.status_code == 200
        confirmed = confirm.json()["receipt"]
        assert confirmed["当前主题"] == "账户安全"
        assert confirmed["事件历史"][-1]["类型"] == "工作台人工确认"
        # 待办更正仍是独立记录，没有被这次确认自动办掉。
        assert confirmed["更正记录"][0]["办理状态"] == "待办理"
        assert confirmed["status"] == "待处理更正"

        # 办理后来更正
        event_id = rcpt["更正记录"][0]["event_id"]
        handle = client.post(
            f"/api/triage/referrals/{receipt_id}/corrections/{event_id}/handle",
            json={"decision": "apply", "operator": "坐席阿明"},
        )
        assert handle.status_code == 200
        handled_body = handle.json()
        assert handled_body["receipt"]["更正记录"][0]["办理状态"] == "已办理"
        assert handled_body["receipt"]["status"] == "已确认"

        # 通用资源入口 /api/referral 同样可读
        generic = client.get("/api/referral?size=50").json()
        assert generic["total"] == 1
        assert generic["items"][0]["咨询编号"] == "Q801"

        # 通用 POST 可按来源反馈编号发起转介（新反馈 30）
        seed_desk_feedback(30, text="搜索关键词没有对应结果", suggested="内容检索")
        created = client.post(
            "/api/referral", json={"values": {"来源反馈id": "30"}}
        ).json()
        assert created["ok"] is True
        assert created["entry"]["咨询编号"] == "Q802"

    def test_referral_endpoint_404_for_unknown_feedback(self):
        from fastapi.testclient import TestClient
        from app.main import app

        client = TestClient(app)
        resp = client.post("/api/triage/404/referral")
        assert resp.status_code == 404

    def test_generic_referral_action_sync(self):
        from fastapi.testclient import TestClient
        from app.main import app

        client = TestClient(app)
        seed_desk_feedback(19)
        rid = client.post("/api/triage/19/referral").json()["receipt"]["id"]
        from app import triage_db

        triage_db.save_review(19, "账户安全")
        action = client.post(f"/api/referral/{rid}/actions", json={"action": "同步首页更正"})
        assert action.status_code == 200
        assert action.json()["ok"] is True
        assert action.json()["entry"]["status"] == "待处理更正"
