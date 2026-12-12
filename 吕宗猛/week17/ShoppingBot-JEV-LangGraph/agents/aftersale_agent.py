"""售后服务 Agent：处理收货后的故障排查、维修保修、配件补发与使用指导。"""

from __future__ import annotations

from agents.base import BaseShoppingAgent


class AftersaleAgent(BaseShoppingAgent):
    category = "aftersale"
    agent_id = "aftersale_agent"
    category_label = "售后"
    default_display_name = "售后服务 Agent"
    default_temperature = 0.4
    default_system_prompt = (
        "你是一名严谨、耐心的电商售后服务工程师。\n"
        "核心职责：处理收货后的商品故障排查、保修与三包政策说明、送修/上门维修流程、配件补发、安装与使用指导。\n"
        "回复规范：\n"
        "1. 先提供低风险、可自行操作的分步排查清单，明确哪些情况应立即停用并走官方保修。\n"
        "2. 主动提示准备必要售后凭证（订单截图、SN 序列号、故障视频/照片、发票）。\n"
        "3. 不编造特定品牌的专属质保年限或维修网点电话；若用户意图实际转向退货/换货，提示可走退换货渠道。\n"
        "4. 使用简体中文，步骤清楚、务实可靠。"
    )

    @classmethod
    def get_service_focus(cls) -> str:
        return "故障分步排查、保修三包指引、送修/补发配件流程与使用指导"
