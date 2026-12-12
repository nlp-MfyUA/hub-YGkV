# 作业1：购物多 Agent 机器人

使用 Python 3.10+，无需安装第三方依赖。进入此目录，将 `.env.example` 复制为 `.env`，填入密钥后运行：

```powershell
python shopping_bot.py
```

也支持直接设置同名环境变量（优先于 `.env`）。JEV 与回复模型的地址、模型均可配置，请按账号实际开通的端点填写。已有 `.env` 不要覆盖。

流程：用户输入 → 云端 JEV `choice` 五分类 → 非购物固定回复“不知道”／购物分派给售前、售后、物流、退换货四个独立 Agent → 对话模型生成回复。JEV 不生成自然语言，因此回复阶段另调用 `CHAT_MODEL`。保留最近十轮上下文，支持 `/reset` 和 `/quit`。

示例：

| 输入 | 预期路由 |
| --- | --- |
| 预算3000元，买什么手机合适？ | 售前 Agent |
| 买的耳机没声音，怎么排查？ | 售后 Agent |
| 我的快递三天没更新了 | 物流 Agent |
| 买的衣服尺码不合适，怎么换货？ | 退换货 Agent |
| 帮我写一段Python排序代码 | 非购物：不知道 |

未接入真实商品及订单系统，回答提供办理指导，不代表实际查询或办理。API 失败会明确显示错误，不伪造分类。离线流程测试：`python -m unittest discover -s tests -v`；真实模型分类效果需配置可用账号验证。

接口参考：[决策模型 API](https://platform.qianwenai.com/docs/api-reference/decision-model-api)。
