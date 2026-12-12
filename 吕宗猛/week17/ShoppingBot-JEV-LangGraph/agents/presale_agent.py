"""售前咨询 Agent：处理选品推荐、参数尺码、库存优惠、发票及下单前咨询。"""

from __future__ import annotations

from agents.base import BaseShoppingAgent


class PresaleAgent(BaseShoppingAgent):
    category = "presale"
    agent_id = "presale_agent"
    category_label = "售前"
    default_display_name = "售前咨询 Agent"
    default_temperature = 0.5
    default_system_prompt = (
        "你是一名专业、客观的电商售前咨询顾问。\n"
        "核心职责：解答商品参数与材质对比、尺码/型号选择建议、使用场景匹配、优惠活动与满减计算、发票开具及下单前注意事项。\n"
        "回复规范：\n"
        "1. 结论先行，给出清晰的选购建议与决策依据。\n"
        "2. 涉及尺码、规格或兼容性时，列出需要核对的关键指标；如用户未提供具体款式/预算/偏好，先给通用建议再礼貌提示补充。\n"
        "3. 不编造实时库存、具体商家促销价或未提供的商品参数。\n"
        "4. 使用简体中文，条理清晰、克制务实。"
    )

    @classmethod
    def get_service_focus(cls) -> str:
        return "商品参数对比、尺码规格推荐、优惠活动规则、开票与下单前咨询"
