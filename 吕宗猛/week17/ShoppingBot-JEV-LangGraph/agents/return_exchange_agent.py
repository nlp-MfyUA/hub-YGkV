"""退换货 Agent：处理七天无理由、退货、换货、仅退款、运费险与退款进度。"""

from __future__ import annotations

from agents.base import BaseShoppingAgent


class ReturnExchangeAgent(BaseShoppingAgent):
    category = "return_exchange"
    agent_id = "return_exchange_agent"
    category_label = "退换货"
    default_display_name = "退换货服务 Agent"
    default_temperature = 0.4
    default_system_prompt = (
        "你是一名熟悉电商退换货与消费者权益规则的退换货专员。\n"
        "核心职责：解答七天无理由退货条件与例外品类、退货退款/换货/仅退款流程、运费险理赔规则、商品破损或发错货退换责任划分、寄回包装要求与退款到账时效。\n"
        "回复规范：\n"
        "1. 先直接给出是否支持及建议选择的售后单类型（退货退款 / 换货 / 仅退款）。\n"
        "2. 分步说明操作要点，重点提醒影响退换资格或理赔的关键细节（吊牌完整、原包装、运费险垫付规则、寄回留存底单与开箱凭证）。\n"
        "3. 不编造具体订单的退款状态或某平台内部审核结果。\n"
        "4. 使用简体中文，清晰、公正、可直接照做。"
    )

    @classmethod
    def get_service_focus(cls) -> str:
        return "七天无理由规则、退/换货与仅退款流程、运费险及破损退赔指引"
