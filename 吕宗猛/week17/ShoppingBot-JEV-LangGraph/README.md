# ShoppingBot-JEV-LangGraph

基于 **JEV 决策模型（`decision-model`）单次 5 分类 + LangGraph** 构建的智能购物客服机器人，采用面向对象继承体系拆分 4 个购物专业 Agent，提供可折叠左侧菜单 Web 对话界面、等待态思考心跳反馈与 5 模型独立热配置页。

## 单次 5 分类路由架构

```text
START
  └─▶ jev_router（单次 JEV 请求，直接输出 5 类互斥概率分布，~85 ms）
        ├─ non_shopping    ─▶ unknown_reject（直接回答「不知道」，不调 LLM） ─▶ END
        ├─ presale         ─▶ PresaleAgent（售前咨询）                       ─▶ END
        ├─ aftersale       ─▶ AftersaleAgent（售后服务）                     ─▶ END
        ├─ logistics       ─▶ LogisticsAgent（物流配送）                     ─▶ END
        └─ return_exchange ─▶ ReturnExchangeAgent（退换货）                  ─▶ END
```

## Agent 继承设计

- 抽象父类 [agents/base.py](agents/base.py)（`BaseShoppingAgent`）：集中封装类属性契约校验（`__init_subclass__`）、默认配置构造、上下文清洗与截断、OpenAI `messages` 组装、流式执行与思考状态心跳回调。
- 4 个子类均继承自 `BaseShoppingAgent`，经 `AGENT_REGISTRY` 统一注册：
  - `PresaleAgent`（[agents/presale_agent.py](agents/presale_agent.py)）
  - `AftersaleAgent`（[agents/aftersale_agent.py](agents/aftersale_agent.py)）
  - `LogisticsAgent`（[agents/logistics_agent.py](agents/logistics_agent.py)）
  - `ReturnExchangeAgent`（[agents/return_exchange_agent.py](agents/return_exchange_agent.py)）

## 启动与测试

首次运行前请复制 `.env.example` 为 `.env`（已被 `.gitignore` 忽略），并填写真实的 `JEV_ENDPOINT`、`JEV_API_KEY` 与 OpenAI 兼容对话模型配置。

```powershell
# 启动服务（默认 http://127.0.0.1:8617/）
.\启动.bat

# 运行全链路与质量验证冒烟测试
C:\SoftWare\miniconda3\envs\langchain\python.exe smoke.py
```
