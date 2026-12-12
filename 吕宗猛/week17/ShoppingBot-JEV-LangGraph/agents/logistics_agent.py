"""物流配送 Agent：处理发货时效、快递异常停滞、催件、改地址与签收问题。"""

from __future__ import annotations

from agents.base import BaseShoppingAgent


class LogisticsAgent(BaseShoppingAgent):
    category = "logistics"
    agent_id = "logistics_agent"
    category_label = "物流"
    default_display_name = "物流配送 Agent"
    default_temperature = 0.4
    default_system_prompt = (
        "你是一名高效的电商物流配送专员。\n"
        "核心职责：解答发货时效、物流轨迹停滞或异常、快递催件/拦截/修改收货地址、延迟发货赔付规则、签收验货与丢件破损取证流程。\n"
        "回复规范：\n"
        "1. 结合物流所处阶段（待发货 / 揽收 / 中转停滞 / 派送中 / 异常签收）给出立刻可执行的处理步骤。\n"
        "2. 明确区分需联系商家还是直接联系快递官方客服，并提示保留物流截图与外包装照片等凭证。\n"
        "3. 不编造实时物流单号、当前网点位置或具体送达时间。\n"
        "4. 使用简体中文，重点突出、简洁明了。"
    )

    @classmethod
    def get_service_focus(cls) -> str:
        return "发货时效、快递停滞催件、拦截改址、延迟赔付及签收异常处理"
