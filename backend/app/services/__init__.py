"""领域服务注册表：通用资源路由按模块 key 分派到独立业务服务。"""
from __future__ import annotations

from app.services.base import BaseModuleService
from app.services.inquiry import InquiryService
from app.services.intent_predict import IntentPredictService
from app.services.human_review import HumanReviewService
from app.services.category import CategoryService
from app.services.keyword_lib import KeywordLibService
from app.services.similar_case import SimilarCaseService
from app.services.feedback import FeedbackService
from app.services.routing import RoutingService
from app.services.model_stats import ModelStatsService
from app.services.batch_load import BatchLoadService
from app.services.agent import AgentService
from app.services.escalation import EscalationService
from app.services.template_reply import TemplateReplyService
from app.services.sla import SlaService
from app.services.quality import QualityService
from app.services.knowledge import KnowledgeService
from app.services.label_tool import LabelToolService
from app.services.threshold import ThresholdService
from app.services.referral import ReferralService

SERVICES: dict[str, BaseModuleService] = {
    "inquiry": InquiryService(),
    "intent_predict": IntentPredictService(),
    "human_review": HumanReviewService(),
    "category": CategoryService(),
    "keyword_lib": KeywordLibService(),
    "similar_case": SimilarCaseService(),
    "feedback": FeedbackService(),
    "routing": RoutingService(),
    "model_stats": ModelStatsService(),
    "batch_load": BatchLoadService(),
    "agent": AgentService(),
    "escalation": EscalationService(),
    "template_reply": TemplateReplyService(),
    "sla": SlaService(),
    "quality": QualityService(),
    "knowledge": KnowledgeService(),
    "label_tool": LabelToolService(),
    "threshold": ThresholdService(),
    # 分拣转介回执：运行期台账模块 triage_referral 的资源入口。
    "referral": ReferralService(),
}

# 兼容不同入口对回执模块 key 的称呼，都分派到同一张台账。
for _alias in ("triage_referral", "referral_receipt", "referral_receipts"):
    SERVICES[_alias] = SERVICES["referral"]


def service_for(module: str) -> BaseModuleService | None:
    return SERVICES.get(module)
