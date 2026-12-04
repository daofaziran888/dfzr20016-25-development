"""分拣转介回执领域服务。

首页桌面（/desk）办完一条用户反馈后，客服不必再把原话手抄进咨询登记：
转介回执把「原话、机器主题、人工标签」一并交给咨询登记。

业务约定（对应需求场景）：

* 原反馈编号（首页反馈 id，例如 19）始终留作出处，回执与咨询记录都保留它；
  落到咨询登记后生成**独立咨询编号**（``Q`` 开头，第一张回执为 Q801）。
* 同一原反馈按原回执重复发出转介是幂等的：只返回同一张回执、同一个咨询号，
  不会新建第二条咨询。
* 原始预测与人工更正到达工作台的先后可能不同：
  - 转介时只有机器建议 → 回执/咨询进入「待复核」，机器主题只是建议，
    不等于坐席已经确认账户主题；
  - 转介后首页又保存了更正（如 19 由「账户登录」改为「账户安全」）→
    ``sync_from_feedback`` 追加一条**独立的标签同步记录**，状态为待办理，
    不自动改写转介当时实际接收的主题快照；
  - 坐席在工作台已做的人工确认作为不可变事件留在旧咨询的办理历史里，
    后同步的标签另有记录，不会被冒充成那次人工已经办过。
* 坐席在 Q 编号咨询上办理后续更正后，同步记录变为已办理，回执与咨询的
  当前主题随之更新；刷新即可看到更正是否已由该咨询办理。

存储：回执台账放在工作台模块仓库的运行期模块 ``triage_referral``
（不在 18 个种子模块内，因此不影响种子模块数量约定）。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app import triage_db
from app.services.base import BaseModuleService
from app.store import store

REFERRAL_MODULE = "triage_referral"
# Q 编号序列从 800 起步：第一张转介回执对应 Q801，与场景里的 Q801 一致。
Q_NUMBER_BASE = 800
OPERATOR_DEFAULT = "首页值班员"


class ReferralError(ValueError):
    """转介流程的可预期业务错误（路由层映射为 4xx）。"""


class ReferralNotFound(ReferralError):
    """原反馈或回执不存在。"""


def now_text() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _coerce_feedback_id(value: Any) -> int:
    """接受 ``19``、``"19"``、``"#19"``、``"DESK-FB-19"`` 之类出处写法。"""
    if isinstance(value, int):
        return value
    text = str(value or "").strip()
    digits = "".join(ch for ch in text if ch.isdigit())
    if not digits:
        raise ReferralError("来源反馈编号无效")
    return int(digits)


class ReferralService(BaseModuleService):
    MODULE = REFERRAL_MODULE
    ENTITY = "分拣转介回执"
    OPERATION_TERM = "转介到咨询登记"
    LIST_FIELDS = [
        "回执编号",
        "咨询编号",
        "来源反馈id",
        "原话",
        "机器主题",
        "人工标签",
        "反馈时间",
        "接收时间",
        "接待主题",
        "回执状态",
    ]
    REQUIRED_FIELDS = ["来源反馈id"]
    STATUS_ORDER = ["待复核", "待核实", "待处理更正", "已确认"]
    ACTION_RULES = {}

    # ------------------------------------------------------------------ 查询

    def list_receipts(self) -> list[dict[str, Any]]:
        rows = list(store.rows(self.MODULE))
        rows.sort(key=lambda r: int(r.get("id", 0)), reverse=True)
        return [self._public(r) for r in rows]

    def get_receipt(self, receipt_id: int) -> dict[str, Any] | None:
        row = store.find(self.MODULE, int(receipt_id))
        return self._public(row) if row else None

    def find_by_feedback(self, feedback_id: int) -> dict[str, Any] | None:
        fid = int(feedback_id)
        for row in store.rows(self.MODULE):
            if int(row.get("来源反馈id", -1) or -1) == fid:
                return self._public(row)
        return None

    def find_by_inquiry_id(self, inquiry_id: int) -> dict[str, Any] | None:
        iid = int(inquiry_id)
        for row in store.rows(self.MODULE):
            if int(row.get("咨询id", -1) or -1) == iid:
                return self._public(row)
        return None

    def summary_for_feedback(self, feedback_id: int) -> dict[str, Any] | None:
        receipt = self.find_by_feedback(feedback_id)
        if receipt is None:
            return None
        pending = sum(
            1 for c in receipt.get("更正记录", []) if c.get("办理状态") == "待办理"
        )
        return {
            "receipt_id": receipt["id"],
            "回执编号": receipt.get("回执编号"),
            "咨询编号": receipt.get("咨询编号"),
            "咨询id": receipt.get("咨询id"),
            "回执状态": receipt.get("status"),
            "待办更正数": pending,
        }

    @staticmethod
    def _public(row: dict[str, Any]) -> dict[str, Any]:
        """对外返回台账行本身（含事件历史/更正记录），补一个待办计数。"""
        result = dict(row)
        result["待办更正数"] = sum(
            1 for c in row.get("更正记录", []) if c.get("办理状态") == "待办理"
        )
        return result

    def _next_receipt_id(self, rows: list[dict[str, Any]]) -> int:
        return max((int(r.get("id", 0) or 0) for r in rows), default=0) + 1

    @staticmethod
    def _next_q_number(rows: list[dict[str, Any]]) -> str:
        numbers = []
        for row in rows:
            no = str(row.get("咨询编号", ""))
            if no.startswith("Q") and no[1:].isdigit():
                numbers.append(int(no[1:]))
        return f"Q{max(numbers, default=Q_NUMBER_BASE) + 1}"

    # ------------------------------------------------------------ 转介创建

    def create_referral(
        self,
        feedback_id: int,
        *,
        operator: str = OPERATOR_DEFAULT,
    ) -> tuple[dict[str, Any], bool]:
        """把首页反馈转介到咨询登记。

        返回 ``(回执, 是否新建)``。已存在同来源反馈的回执时幂等返回旧回执，
        不新建咨询号。
        """
        fid = int(feedback_id)
        existing = self.find_by_feedback(fid)
        if existing is not None:
            return existing, False

        feedback = triage_db.get_feedback(fid)
        if feedback is None:
            raise ReferralNotFound(f"首页反馈 #{fid} 不存在，无法发出转介")

        rows = list(store.rows(self.MODULE))
        receipt_id = self._next_receipt_id(rows)
        inquiry_no = self._next_q_number(rows)
        now = now_text()

        text = str(feedback.get("text") or "").strip()
        machine_topic = feedback.get("suggested") or None
        manual_label = feedback.get("reviewed") or None
        feedback_time = feedback.get("created_at") or now
        operator = (operator or OPERATOR_DEFAULT).strip() or OPERATOR_DEFAULT

        if manual_label:
            received_topic: str | None = manual_label
            topic_source = "首页人工标签"
            status = "待核实"
            confirm_state = f"转介时已带首页人工标签「{manual_label}」，待工作台核实"
        elif machine_topic:
            received_topic = machine_topic
            topic_source = "机器建议"
            status = "待复核"
            confirm_state = "仅含模型建议，材料进入待复核；机器主题不等于坐席已确认"
        else:
            received_topic = None
            topic_source = "无"
            status = "待复核"
            confirm_state = "机器证据不足，材料进入待人工复核"

        # 1) 在咨询登记生成独立咨询编号（Q801…），原话作为咨询内容。
        from app.services.inquiry import InquiryService

        inquiry_values = {
            "用户编号": f"DESK-FB-{fid:04d}",
            "咨询内容": text,
            "咨询渠道": "首页分拣转介",
            "登记时间": str(feedback_time)[:16],
            "登记编号": inquiry_no,
            "负责人": operator,
            "生效版本": "v1.0",
            "备注说明": (
                f"分拣转介回执 FJ-{receipt_id:04d}｜出处：首页桌面反馈 #{fid}｜"
                f"机器主题：{machine_topic or '无'}｜人工标签：{manual_label or '无'}"
            ),
        }
        with store.edit("inquiry"):
            inquiry, missing = InquiryService()._create_entry_core(inquiry_values)
            if missing:
                raise ReferralError(f"咨询登记缺少必填字段：{'、'.join(missing)}")
            inquiry["status"] = "待确认"
            inquiry["pending"] = True
            inquiry["abnormal"] = status == "待复核"
            inquiry.update(
                {
                    "转介回执编号": f"FJ-{receipt_id:04d}",
                    "来源反馈id": fid,
                    "来源": f"首页桌面反馈 #{fid}",
                    "机器主题": machine_topic,
                    "人工标签": manual_label,
                    "接待主题": received_topic,
                    "当前主题": received_topic,
                    "主题确认状态": confirm_state,
                    "反馈时间": feedback_time,
                    "办理历史": [
                        {
                            "event_id": f"E{receipt_id}-01",
                            "类型": "转介接收",
                            "时间": now,
                            "操作人": operator,
                            "主题": received_topic,
                            "说明": (
                                f"首页反馈 #{fid} 的分拣转介回执送达，"
                                f"独立咨询编号 {inquiry_no}；"
                                f"实际接收主题：{received_topic or '无'}（{topic_source}）"
                            ),
                        }
                    ],
                }
            )
        inquiry_id = int(inquiry["id"])

        # 2) 写分拣转介回执台账（含首张「转介接收」事件快照）。
        first_event = {
            "event_id": f"E{receipt_id}-01",
            "类型": "转介接收",
            "时间": now,
            "操作人": operator,
            "主题": received_topic,
            "主题来源": topic_source,
            "说明": (
                f"接收首页反馈 #{fid} 的分拣转介回执：原话已落入咨询登记，"
                f"生成独立咨询编号 {inquiry_no}；"
                f"机器主题={machine_topic or '无'}，人工标签={manual_label or '无'}；"
                f"反馈时间={feedback_time}。"
            ),
        }
        receipt: dict[str, Any] = {
            "id": receipt_id,
            "回执编号": f"FJ-{receipt_id:04d}",
            "咨询编号": inquiry_no,
            "咨询id": inquiry_id,
            # 原反馈编号以多种等价键保留，方便不同入口回查。
            "来源反馈id": fid,
            "feedback_id": fid,
            "source_feedback_id": fid,
            "原反馈编号": f"#{fid}",
            "来源": f"首页桌面反馈 #{fid}",
            "原话": text,
            "原文": text,
            "用户原话": text,
            "机器主题": machine_topic,
            "模型主题": machine_topic,
            "机器分数": feedback.get("score"),
            "相近样本": feedback.get("example"),
            "人工标签": manual_label,
            "首页人工标签": manual_label,
            "接收时人工标签": manual_label,
            "已同步标签": manual_label,
            "反馈时间": feedback_time,
            "接收时间": now,
            "接待主题": received_topic,
            "接收主题来源": topic_source,
            "当前主题": received_topic,
            "主题确认状态": confirm_state,
            "回执状态": status,
            "status": status,
            "pending": True,
            "abnormal": status == "待复核",
            "咨询渠道": "首页分拣转介",
            "操作员": operator,
            "更正记录": [],
            "事件历史": [first_event],
            "created_at": now,
            "updated_at": now,
        }
        with store.edit(self.MODULE):
            ledger = store.rows(self.MODULE)
            # 并发兜底：同一来源反馈已被别的请求建过回执时，幂等返回旧回执。
            for row in ledger:
                if int(row.get("来源反馈id", -1) or -1) == fid:
                    return self._public(row), False
            ledger.append(receipt)

        # 3) 把首页机器判断登记进意图预测，便于工作台继续分流。
        self._append_intent_prediction(receipt, feedback)

        # 4) 只有模型建议（没有人工标签）时，材料进入人工复核队列。
        if not manual_label:
            self._append_human_review(receipt, machine_topic)

        return self._public(receipt), True

    def _append_intent_prediction(
        self, receipt: dict[str, Any], feedback: dict[str, Any]
    ) -> None:
        machine = receipt.get("机器主题")
        now = now_text()
        with store.edit("intent_predict"):
            rows = store.rows("intent_predict")
            pred_id = max((int(r.get("id", 0) or 0) for r in rows), default=0) + 1
            rows.append(
                {
                    "id": pred_id,
                    "原始咨询": receipt["原话"],
                    "预测分类": machine or "证据不足，待人工复核",
                    "置信度分数": str(feedback.get("score") if feedback.get("score") is not None else ""),
                    "预测时间": now,
                    "登记编号": f"INTE-{pred_id:04d}",
                    "负责人": receipt.get("操作员", OPERATOR_DEFAULT),
                    "生效版本": "v1.0",
                    "备注说明": (
                        f"分拣转介回执 {receipt['回执编号']} 同步首页反馈"
                        f"#{receipt['来源反馈id']} 的机器主题；咨询 {receipt['咨询编号']}"
                    ),
                    "status": "草稿",
                    "pending": True,
                    "abnormal": not machine,
                    "转介回执编号": receipt["回执编号"],
                    "咨询编号": receipt["咨询编号"],
                    "来源反馈id": receipt["来源反馈id"],
                }
            )

    def _append_human_review(self, receipt: dict[str, Any], machine_topic: str | None) -> None:
        now = now_text()
        with store.edit("human_review"):
            rows = store.rows("human_review")
            review_id = max((int(r.get("id", 0) or 0) for r in rows), default=0) + 1
            rows.append(
                {
                    "id": review_id,
                    "原预测分类": machine_topic or "待确认",
                    "人工判定": "",
                    "修正原因": "首页转介材料仅含模型建议，进入工作台待复核",
                    "复核人": "",
                    "登记编号": f"HUMA-{review_id:04d}",
                    "负责人": receipt.get("操作员", OPERATOR_DEFAULT),
                    "生效版本": "v1.0",
                    "备注说明": (
                        f"分拣转介回执 {receipt['回执编号']}｜来源桌面反馈"
                        f"#{receipt['来源反馈id']}｜咨询 {receipt['咨询编号']}｜"
                        f"机器主题：{machine_topic or '无'}"
                    ),
                    "status": "草稿",
                    "pending": True,
                    "abnormal": True,
                    "转介回执编号": receipt["回执编号"],
                    "咨询编号": receipt["咨询编号"],
                    "来源反馈id": receipt["来源反馈id"],
                }
            )

    # ----------------------------------------------------- 标签更正同步

    def sync_from_feedback(
        self, feedback_id: int, *, reason: str = "首页标签更新"
    ) -> dict[str, Any] | None:
        """拉取首页反馈最新人工标签；与上次同步不同则追加独立更正记录。

        转介后首页才改标签时，这里保证工作台能接到更正，且不覆盖转介当时
        的接收主题快照、不改动已有工作台人工确认事件。
        """
        fid = int(feedback_id)
        receipt = self.find_by_feedback(fid)
        if receipt is None:
            return None
        feedback = triage_db.get_feedback(fid)
        if feedback is None:
            raise ReferralNotFound(f"首页反馈 #{fid} 不存在")

        latest_label = feedback.get("reviewed") or None
        with store.edit(self.MODULE):
            current = store.find(self.MODULE, receipt["id"])
            if current is None:
                return None
            baseline = current.get("已同步标签", current.get("接收时人工标签")) or None
            if latest_label and latest_label != baseline:
                now = now_text()
                seq = len(current.get("事件历史", [])) + 1
                event_id = f"E{current['id']}-{seq:02d}"
                previous = current.get("人工标签") or current.get("机器主题")
                correction = {
                    "event_id": event_id,
                    "类型": "首页标签更正",
                    "来源反馈id": fid,
                    "原主题": previous,
                    "新主题": latest_label,
                    "同步时间": feedback.get("reviewed_at") or feedback.get("created_at") or now,
                    "同步原因": reason,
                    "办理状态": "待办理",
                    "办理决定": None,
                    "办理人": None,
                    "办理时间": None,
                }
                current.setdefault("更正记录", []).append(correction)
                current.setdefault("事件历史", []).append(
                    {
                        "event_id": event_id,
                        "类型": "首页标签更正",
                        "时间": now,
                        "操作人": "首页值班员",
                        "主题": latest_label,
                        "原主题": previous,
                        "办理状态": "待办理",
                        "说明": (
                            f"首页反馈 #{fid} 的人工标签由「{previous or '无'}」"
                            f"更正为「{latest_label}」（{reason}）。"
                            f"该同步另立记录，需咨询 {current['咨询编号']} 显式办理，"
                            f"不会自动视为已接待主题。"
                        ),
                    }
                )
                current["人工标签"] = latest_label
                current["首页人工标签"] = latest_label
                current["已同步标签"] = latest_label
                current["status"] = "待处理更正"
                current["回执状态"] = "待处理更正"
                current["pending"] = True
                current["abnormal"] = True
                current["updated_at"] = now
                synced = self._public(current)
            else:
                synced = self._public(current)

        # 把最新标签旁路写到咨询记录上（不动接待快照与办理历史）。
        self._patch_inquiry(
            int(receipt["咨询id"]),
            {"最新人工标签": latest_label, "回执最新状态": synced["status"]},
            history_event=None,
        )
        return synced

    # ----------------------------------------------------- 工作台人工确认

    def confirm_topic(
        self, receipt_id: int, topic: str, *, operator: str = "坐席"
    ) -> dict[str, Any]:
        """坐席在回执上显式核实并确认接待主题（独立留痕）。"""
        topic = str(topic or "").strip()
        if not topic:
            raise ReferralError("请选择要确认的接待主题")
        operator = (operator or "坐席").strip() or "坐席"
        with store.edit(self.MODULE):
            receipt = store.find(self.MODULE, int(receipt_id))
            if receipt is None:
                raise ReferralNotFound(f"分拣转介回执 {receipt_id} 不存在")
            self._append_manual_confirmation(
                receipt,
                topic=topic,
                operator=operator,
                kind="工作台人工确认",
                origin=f"坐席在分拣转介回执中核实咨询 {receipt['咨询编号']} 的接待主题",
                detail=f"坐席核实后确认接待主题为「{topic}」。该确认作为独立办理事件留痕。",
            )
            result = self._public(receipt)
            inquiry_id = int(receipt["咨询id"])
        self._patch_inquiry(
            inquiry_id,
            {
                "当前主题": topic,
                "主题确认状态": f"工作台已人工确认「{topic}」",
                "接待主题": receipt.get("接待主题") or topic,
            },
            history_event={
                "类型": "工作台人工确认",
                "时间": now_text(),
                "操作人": operator,
                "主题": topic,
                "说明": f"咨询 {result['咨询编号']} 经工作台人工确认接待主题「{topic}」",
            },
        )
        return result

    def record_inquiry_confirmation(
        self, inquiry_id: int, *, operator: str = "坐席", action: str = "登记咨询"
    ) -> dict[str, Any] | None:
        """咨询登记通用动作（如「登记咨询」）发生时，把人工确认补进回执历史。

        同一咨询的同一动作只留一条来历记录，避免重复点击把历史刷成多条；
        后到的首页标签同步仍然是独立的待办记录。
        """
        receipt = self.find_by_inquiry_id(inquiry_id)
        if receipt is None:
            return None
        operator = (operator or "坐席").strip() or "坐席"
        appended: dict[str, Any] | None = None
        with store.edit(self.MODULE):
            current = store.find(self.MODULE, receipt["id"])
            if current is None:
                return None
            already = any(
                e.get("类型") == "工作台人工确认" and e.get("关联动作") == action
                for e in current.get("事件历史", [])
            )
            if not already:
                topic = current.get("当前主题") or current.get("接待主题")
                self._append_manual_confirmation(
                    current,
                    topic=topic or "",
                    operator=operator,
                    kind="工作台人工确认",
                    origin=f"咨询 {current['咨询编号']} 执行咨询登记动作「{action}」",
                    detail=(
                        f"坐席在咨询登记中执行「{action}」，"
                        f"该次人工确认的来历保留在旧咨询 {current['咨询编号']} 的办理历史。"
                    ),
                    extra={"关联动作": action},
                )
                appended = current["事件历史"][-1]
            result = self._public(current)
        if appended is not None:
            self._patch_inquiry(inquiry_id, {}, history_event=appended)
        return result

    def record_review_confirmation(
        self, review_row: dict[str, Any], *, operator: str = "复核员"
    ) -> dict[str, Any] | None:
        """人工复核模块提交与转介关联的复核记录时，在回执历史留痕。"""
        fid = review_row.get("来源反馈id")
        receipt = self.find_by_feedback(int(fid)) if fid is not None else None
        if receipt is None and review_row.get("转介回执编号"):
            matched = next(
                (r for r in store.rows(self.MODULE)
                 if r.get("回执编号") == review_row.get("转介回执编号")),
                None,
            )
            receipt = self._public(matched) if matched else None
        if receipt is None:
            return None
        topic = review_row.get("人工判定") or receipt.get("当前主题")
        appended: dict[str, Any] | None = None
        with store.edit(self.MODULE):
            current = store.find(self.MODULE, receipt["id"])
            if current is None:
                return None
            self._append_manual_confirmation(
                current,
                topic=str(topic or ""),
                operator=str(review_row.get("复核人") or operator or "复核员"),
                kind="工作台人工复核",
                origin=f"人工复核记录 {review_row.get('登记编号', '')} 提交",
                detail=(
                    f"工作台人工复核判定主题「{topic}」；"
                    f"原预测「{review_row.get('原预测分类') or '—'}」。"
                    f"该复核独立留痕，不替代首页后续标签同步的办理。"
                ),
                extra={"关联复核编号": review_row.get("登记编号", "")},
            )
            appended = current["事件历史"][-1]
            result = self._public(current)
        inquiry_id = int(current["咨询id"])
        self._patch_inquiry(inquiry_id, {"当前主题": topic}, history_event=appended)
        return result

    def _append_manual_confirmation(
        self,
        receipt: dict[str, Any],
        *,
        topic: str,
        operator: str,
        kind: str,
        origin: str,
        detail: str,
        extra: dict[str, Any] | None = None,
    ) -> None:
        now = now_text()
        seq = len(receipt.get("事件历史", [])) + 1
        event = {
            "event_id": f"E{receipt['id']}-{seq:02d}",
            "类型": kind,
            "时间": now,
            "操作人": operator,
            "主题": topic,
            "来历": origin,
            "说明": detail,
        }
        if extra:
            event.update(extra)
        receipt.setdefault("事件历史", []).append(event)
        if topic:
            receipt["当前主题"] = topic
            receipt["主题确认状态"] = f"工作台已人工确认「{topic}」"
        pending = [c for c in receipt.get("更正记录", []) if c.get("办理状态") == "待办理"]
        receipt["status"] = "待处理更正" if pending else "已确认"
        receipt["回执状态"] = receipt["status"]
        receipt["pending"] = receipt["status"] != "已确认"
        receipt["updated_at"] = now

    # ----------------------------------------------------- 更正办理

    def handle_correction(
        self,
        receipt_id: int,
        event_id: str,
        decision: str = "apply",
        *,
        operator: str = "坐席",
    ) -> dict[str, Any]:
        decision = decision if decision in ("apply", "ignore") else "apply"
        operator = (operator or "坐席").strip() or "坐席"
        with store.edit(self.MODULE):
            receipt = store.find(self.MODULE, int(receipt_id))
            if receipt is None:
                raise ReferralNotFound(f"分拣转介回执 {receipt_id} 不存在")
            correction = next(
                (c for c in receipt.get("更正记录", []) if c.get("event_id") == event_id),
                None,
            )
            if correction is None:
                raise ReferralNotFound(f"更正记录 {event_id} 不存在")
            if correction.get("办理状态") != "待办理":
                raise ReferralError(f"更正 {event_id} 已办理（{correction.get('办理状态')}）")

            now = now_text()
            correction["办理状态"] = "已办理" if decision == "apply" else "已忽略"
            correction["办理决定"] = "采用新标签" if decision == "apply" else "忽略"
            correction["办理人"] = operator
            correction["办理时间"] = now

            if decision == "apply":
                new_topic = correction.get("新主题")
                receipt["当前主题"] = new_topic
                receipt["主题确认状态"] = (
                    f"后续更正「{new_topic}」已由咨询 {receipt['咨询编号']} 办理并采用"
                )
                description = (
                    f"坐席 {operator} 在咨询 {receipt['咨询编号']} 办理后续更正："
                    f"接待主题由「{correction.get('原主题') or '无'}」更新为「{new_topic}」。"
                )
                inquiry_patch = {
                    "当前主题": new_topic,
                    "主题确认状态": receipt["主题确认状态"],
                }
                inquiry_history = {
                    "类型": "更正办理",
                    "时间": now,
                    "操作人": operator,
                    "主题": new_topic,
                    "说明": description,
                }
            else:
                description = (
                    f"坐席 {operator} 忽略首页更正「{correction.get('新主题')}」，"
                    f"咨询 {receipt['咨询编号']} 维持当前主题「{receipt.get('当前主题') or '—'}」。"
                )
                inquiry_patch = {}
                inquiry_history = {
                    "类型": "更正办理",
                    "时间": now,
                    "操作人": operator,
                    "主题": receipt.get("当前主题"),
                    "说明": description,
                }

            seq = len(receipt.get("事件历史", [])) + 1
            receipt.setdefault("事件历史", []).append(
                {
                    "event_id": f"E{receipt['id']}-{seq:02d}",
                    "类型": "更正办理",
                    "时间": now,
                    "操作人": operator,
                    "主题": receipt.get("当前主题"),
                    "关联更正": event_id,
                    "办理决定": correction["办理决定"],
                    "说明": description,
                }
            )
            pending = [c for c in receipt.get("更正记录", []) if c.get("办理状态") == "待办理"]
            receipt["status"] = "待处理更正" if pending else "已确认"
            receipt["回执状态"] = receipt["status"]
            receipt["pending"] = bool(pending)
            receipt["updated_at"] = now
            result = self._public(receipt)
            inquiry_id = int(receipt["咨询id"])

        if inquiry_patch or inquiry_history:
            self._patch_inquiry(inquiry_id, inquiry_patch, history_event=inquiry_history)
        return result

    # ----------------------------------------------------- 跨模块回写

    def _patch_inquiry(
        self,
        inquiry_id: int,
        patch: dict[str, Any],
        *,
        history_event: dict[str, Any] | None,
    ) -> None:
        try:
            with store.edit("inquiry"):
                inquiry = store.find("inquiry", int(inquiry_id))
                if inquiry is None:
                    return
                inquiry.update(patch)
                if history_event:
                    inquiry.setdefault("办理历史", []).append(history_event)
        except Exception:  # noqa: BLE001 - 台账主流程已提交，旁路回写失败不影响回执
            # 跨模块回写只是工作台列表的冗余展示；回执台账本身是权威记录。
            pass

    # --------------------------------------------- 通用资源路由适配

    def create_entry(
        self, values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, list[str]]:
        """通用 ``POST /api/referral``：按来源反馈编号发起转介。"""
        raw_id = values.get("来源反馈id") or values.get("feedback_id") or values.get("来源反馈")
        if raw_id in (None, ""):
            return None, ["来源反馈id"]
        try:
            feedback_id = _coerce_feedback_id(raw_id)
            receipt, _created = self.create_referral(
                feedback_id, operator=str(values.get("负责人") or OPERATOR_DEFAULT)
            )
        except ReferralError as exc:
            return None, [str(exc)]
        return receipt, []

    def run_action(
        self, entry_id: int, action: str
    ) -> tuple[dict[str, Any] | None, str]:
        if action == "同步首页更正":
            receipt = store.find(self.MODULE, int(entry_id))
            if receipt is None:
                return None, f"{self.ENTITY} {entry_id} 不存在"
            updated = self.sync_from_feedback(int(receipt["来源反馈id"]))
            if updated is None:
                return None, f"{self.ENTITY} {entry_id} 不存在"
            pending = updated.get("待办更正数", 0)
            return updated, f"已同步首页最新标签（待办理更正 {pending} 条）"
        return super().run_action(entry_id, action)
