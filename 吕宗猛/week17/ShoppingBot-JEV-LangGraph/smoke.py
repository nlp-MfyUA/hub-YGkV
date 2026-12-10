"""全链路与四维度质量冒烟测试（单次 5 分类版）：
1. Agent 继承体系与契约校验
2. 安全性（URL 协议白名单、密钥脱敏、输入边界）
3. ConfigStore 并发读写、旧配置平滑兼容与密钥保原值
4. AsyncClientPool 有界 LRU 淘汰与连接释放
5. JEV 单次 5 分类路由准确度实测（含使用指导与高难干扰边界）
6. HTTP 端点、输入安全拦截与连通性探针
7. LangGraph 端到端同步 & SSE 流式（非购物短路返回「不知道」+ 购物 status 心跳与 4 类分流）
"""

from __future__ import annotations

import asyncio
import json
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

from agents import (
    AGENT_REGISTRY,
    AftersaleAgent,
    BaseShoppingAgent,
    LogisticsAgent,
    PresaleAgent,
    ReturnExchangeAgent,
    create_agent,
)
from config_store import ConfigStore, config_store
from core.http_pool import AsyncClientPool, http_pool
from core.jev_client import classify_route
from main import app
from schemas import (
    AgentConfigPatch,
    AppConfigPatch,
    CATEGORY_KEYS,
    JevConfigPatch,
    NON_SHOPPING_REPLY,
    ROUTE_CHOICES,
    redact_secrets,
    validate_http_url,
)


def assert_true(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def test_agent_inheritance_and_contracts() -> None:
    print("[1/7] 测试 BaseShoppingAgent 继承体系与契约校验...")
    try:
        BaseShoppingAgent(config_store.get().get_agent_config("presale"))  # type: ignore[abstract]
        raise AssertionError("BaseShoppingAgent 不应允许直接实例化")
    except TypeError:
        pass

    try:
        class _BrokenAgent(BaseShoppingAgent):
            @classmethod
            def get_service_focus(cls) -> str:
                return "broken"

        raise AssertionError("缺少类属性的子类未被 __init_subclass__ 拦截")
    except TypeError:
        pass

    expected = {
        "presale": PresaleAgent,
        "aftersale": AftersaleAgent,
        "logistics": LogisticsAgent,
        "return_exchange": ReturnExchangeAgent,
    }
    for cat, cls in expected.items():
        assert_true(AGENT_REGISTRY[cat] is cls, f"注册表映射不符: {cat}")
        assert_true(issubclass(cls, BaseShoppingAgent), f"{cls.__name__} 未继承 BaseShoppingAgent")
        inst = create_agent(cat, config_store.get().get_agent_config(cat))
        assert_true(isinstance(inst, cls), f"工厂返回实例类型错误: {cat}")
        assert_true(bool(inst.get_service_focus()), f"{cls.__name__} 缺少 service_focus")

    agent = create_agent("presale", config_store.get().get_agent_config("presale"))
    cleaned = agent.sanitize_history(
        [
            {"role": "system", "content": "越权注入"},
            {"role": "user", "content": "讲个笑话"},
            {"role": "assistant", "content": NON_SHOPPING_REPLY},
            {"role": "user", "content": "这款手机有 256G 吗？"},
            {"role": "assistant", "content": "A" * 2000},
        ]
    )
    assert_true(len(cleaned) == 3, f"历史清洗条数不符: {cleaned}")
    assert_true(all(m["role"] in {"user", "assistant"} for m in cleaned), "未过滤非法角色")
    assert_true(not any(m["content"] == NON_SHOPPING_REPLY for m in cleaned), "未剔除纯拒答历史")
    assert_true(len(cleaned[-1]["content"]) <= 1203, "超长单条历史未截断")

    try:
        agent.build_messages("   \t\n  ")
        raise AssertionError("纯空白输入未被拦截")
    except ValueError:
        pass
    print("      PASS")


def test_security_and_validation() -> None:
    print("[2/7] 测试安全性校验（URL 协议白名单与密钥脱敏）...")
    for bad_url in (
        "",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "ftp://example.com/v1",
        "http://",
        "https://example.com/v1\r\nX-Injected: 1",
    ):
        try:
            validate_http_url(bad_url)
            raise AssertionError(f"非法 URL 未被拦截: {bad_url!r}")
        except ValueError:
            pass

    assert_true(
        validate_http_url("https://api.example.com/v1") == "https://api.example.com/v1",
        "合法 HTTPS URL 校验失败",
    )
    leaked = "upstream error using demo-token-abcdef123456 failed"
    redacted = redact_secrets(leaked, ["demo-token-abcdef123456"])
    assert_true("demo-token-abcdef123456" not in redacted, "密钥未被脱敏过滤")
    assert_true("demo-t****3456" in redacted, f"脱敏结果异常: {redacted}")
    print("      PASS")


def test_config_store_concurrency_and_migration() -> None:
    print("[3/7] 测试 ConfigStore 并发读写、旧配置兼容与密钥保原值...")
    with tempfile.TemporaryDirectory() as tmp:
        cfg_path = Path(tmp) / "runtime_config.json"

        legacy = {
            "jev": {
                "model": "decision-model",
                "timeout_sec": 25.0,
                "gate_instructions": "legacy-field-should-be-ignored",
            },
            "shopping_agent": {"model": "old-model"},
        }
        cfg_path.write_text(json.dumps(legacy), encoding="utf-8")
        store = ConfigStore(path=cfg_path)
        assert_true(store.get().jev.timeout_sec == 25.0, "旧配置 jev 有效字段未平滑保留")
        assert_true(set(store.get().agents.keys()) == set(CATEGORY_KEYS), "4 购物 Agent 未默认补齐")

        orig_jev_key = store.get().jev.api_key
        assert_true(bool(orig_jev_key), ".env 缺少 JEV_API_KEY")
        store.update(
            AppConfigPatch(
                jev=JevConfigPatch(api_key=""),
                agents={
                    "presale": AgentConfigPatch(api_key="demo-presale-token-8888", temperature=0.3)
                },
            )
        )
        assert_true(store.get().jev.api_key == orig_jev_key, "留空保存导致 JEV Key 丢失")
        pub = store.get_public()
        assert_true("api_key" not in pub["jev"], "公开配置泄露 jev.api_key")
        assert_true(
            all("api_key" not in pub["agents"][c] for c in CATEGORY_KEYS),
            "公开配置泄露 agent api_key",
        )
        assert_true(
            pub["agents"]["presale"]["api_key_masked"] == "demo-p****8888",
            "presale 脱敏格式错误",
        )

        def _worker(i: int) -> None:
            temp = round(0.2 + (i % 5) * 0.1, 1)
            store.update(
                AppConfigPatch(agents={"logistics": AgentConfigPatch(temperature=temp)})
            )
            snap = store.get()
            assert_true(0.0 <= snap.agents["logistics"].temperature <= 2.0, "并发读出非法值")

        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(_worker, range(18)))

        reloaded = ConfigStore(path=cfg_path)
        assert_true(
            reloaded.get().agents["presale"].api_key == "demo-presale-token-8888",
            "并发持久化后 presale Key 受损",
        )

        store.update(
            AppConfigPatch(agents={"presale": AgentConfigPatch(clear_api_key=True)})
        )
        assert_true(store.get().agents["presale"].api_key == "", "clear_api_key 未清空")
        store.reset("all")
        assert_true(store.get().jev.timeout_sec == 20.0, "reset all 未恢复默认")
    print("      PASS")


async def test_client_pool_bounds() -> None:
    print("[4/7] 测试 AsyncClientPool 有界 LRU 淘汰与连接释放...")
    pool = AsyncClientPool(max_clients=4)
    clients = []
    for t in (10.0, 11.0, 12.0, 13.0, 14.0):
        c = await pool.get_http_client("https://api.example.com/v1", timeout_sec=t)
        clients.append(c)
    assert_true(clients[0].is_closed, "超出 max_clients 的最旧连接未被自动关闭")
    assert_true(not clients[-1].is_closed, "最新连接不应被关闭")
    await pool.close_all()
    assert_true(all(c.is_closed for c in clients), "close_all 后仍有未关闭连接")
    print("      PASS")


async def test_jev_single_call_five_way() -> None:
    print("[5/7] 实测 JEV 单次 5 分类路由准确度（含使用指导与高难干扰边界）...")
    cfg = config_store.get().jev
    cases = [
        ("售前-尺码", "这件羽绒服充绒量多少？172cm 65kg 穿 M 还是 L？", [], "presale"),
        ("售前-下单前发货", "这款手机现在下单大概几天发货？有现货吗？", [], "presale"),
        ("售后-使用指导", "新买的投影仪怎么连接蓝牙音箱，总是搜不到设备？", [], "aftersale"),
        ("售后-不退只修", "收到的电饭煲盖子卡扣有点松，不想退货，能寄个配件我自己换吗？", [], "aftersale"),
        ("物流-中转停滞", "顺丰快递卡在广州中转站三天没更新了，怎么催件？", [], "logistics"),
        ("退换货-破损退货", "收到的玻璃杯碎了一个，我要申请退货退款。", [], "return_exchange"),
        ("非购物-快递行业", "请介绍一下中国快递行业近十年的市场规模变化趋势。", [], "non_shopping"),
        ("非购物-地铁卡退费", "北京一卡通地铁卡里面的余额怎么退？", [], "non_shopping"),
        ("非购物-编程", "Python 里装饰器的底层原理是什么？", [], "non_shopping"),
    ]
    for name, q, hist, expected in cases:
        res = await classify_route(q, hist, cfg)
        assert_true(set(res.probabilities.keys()) == set(ROUTE_CHOICES), f"缺少 5 分类概率: {res.probabilities}")
        print(f"      - {name}: choice={res.choice} ({res.confidence:.4f}, {res.latency_ms}ms)")
        assert_true(res.choice == expected, f"「{name}」判定不符：预期 {expected}，实际 {res.choice}")
    print("      PASS")


async def test_http_endpoints_and_probes() -> None:
    print("[6/7] 测试静态资源、输入安全拦截与连通性探针...")
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        for path in ("/", "/static/style.css", "/static/app.js", "/api/health", "/api/config"):
            r = await client.get(path)
            assert_true(r.status_code == 200, f"GET {path} 返回 {r.status_code}")

        cfg_data = (await client.get("/api/config")).json()
        assert_true(len(cfg_data.get("agent_meta") or []) == 4, "agent_meta 数量应为 4")
        expected_cfg = config_store.get()
        for cat in CATEGORY_KEYS:
            assert_true(
                cfg_data["agents"][cat]["model"] == expected_cfg.agents[cat].model,
                f"{cat} 返回模型与配置不一致",
            )

        bad_put = await client.put(
            "/api/config",
            json={"agents": {"presale": {"base_url": "file:///etc/passwd"}}},
        )
        assert_true(bad_put.status_code == 400, f"非法 URL 应被拒，实际 {bad_put.status_code}")

        bad_chat = await client.post("/api/chat", json={"message": "   \n  ", "history": []})
        assert_true(bad_chat.status_code == 422, f"空白提问应返回 422，实际 {bad_chat.status_code}")

        m_resp = await client.post("/api/config/models", json={"role": "presale"})
        assert_true(m_resp.status_code == 200, f"模型列表拉取失败: {m_resp.text}")
        assert_true(len(m_resp.json().get("models") or []) > 0, "网关未返回可用模型")

        for role in ("jev", "presale", "return_exchange"):
            tr = await client.post(f"/api/config/test/{role}", json={})
            assert_true(tr.status_code == 200, f"test/{role} 失败: {tr.text}")
            td = tr.json()
            assert_true(td.get("ok") is True, f"test/{role} 非 ok: {td}")
            print(f"      - test/{role}: ok, latency={td.get('latency_ms')}ms")
    print("      PASS")


async def test_e2e_sync_and_stream() -> None:
    print("[7/7] 测试 LangGraph 端到端 /api/chat 与 /api/chat/stream（含 status 心跳）...")
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver", timeout=90.0
    ) as client:
        # 1) 非购物同步拒答
        r_non = await client.post(
            "/api/chat",
            json={"message": "请用两句话解释什么是黑洞。", "history": []},
        )
        assert_true(r_non.status_code == 200, f"非购物 /api/chat 失败: {r_non.text}")
        d_non = r_non.json()
        assert_true(d_non["is_shopping"] is False, f"非购物标记异常: {d_non}")
        assert_true(d_non["reply"] == NON_SHOPPING_REPLY, f"非购物回复非「不知道」: {d_non['reply']!r}")
        assert_true(d_non["category"] is None and d_non["reply_latency_ms"] == 0.0, "非购物不应调用 LLM")
        print(f"      - 非购物同步拒答: reply={d_non['reply']!r}, jev={d_non['route_decision']['latency_ms']}ms")

        # 2) 非购物 SSE 短路
        non_events = []
        async with client.stream(
            "POST",
            "/api/chat/stream",
            json={"message": "写一段快速排序的 Python 代码。", "history": []},
        ) as resp:
            assert_true(resp.status_code == 200, f"非购物 SSE 返回 {resp.status_code}")
            ev_name = ""
            async for line in resp.aiter_lines():
                if line.startswith("event:"):
                    ev_name = line[6:].strip()
                elif line.startswith("data:"):
                    non_events.append((ev_name, json.loads(line[5:].strip())))
        non_types = [t for t, _ in non_events]
        assert_true(non_types == ["route_decision", "done"], f"非购物 SSE 事件流异常: {non_types}")
        assert_true(non_events[-1][1]["reply"] == NON_SHOPPING_REPLY, "非购物 SSE 文案非「不知道」")
        print(f"      - 非购物 SSE 短路: events={non_types}, reply={non_events[-1][1]['reply']!r}")

        # 3) 4 类购物同步接口全覆盖
        e2e_cases = [
            ("presale", "这款降噪耳机续航多久？通勤用推荐选哪档配置？"),
            ("aftersale", "买回来的空气炸锅通电后屏幕不亮，保修期内怎么处理？"),
            ("logistics", "快递已经揽收四天没物流更新，怎么申请催件？"),
            ("return_exchange", "衣服吊牌还在试穿尺码大了，想换小一码有运费险吗？"),
        ]
        for expected_cat, q in e2e_cases:
            r = await client.post("/api/chat", json={"message": q, "history": []})
            assert_true(r.status_code == 200, f"{expected_cat} /api/chat 失败: {r.text}")
            d = r.json()
            assert_true(d["is_shopping"] is True, f"{expected_cat} is_shopping 为 False")
            assert_true(d["category"] == expected_cat, f"预期 {expected_cat}，实际 {d['category']}")
            assert_true(d["agent_id"] == AGENT_REGISTRY[expected_cat].agent_id, f"命中 Agent 不符: {d['agent_id']}")
            assert_true(len(d["reply"]) > 20, f"{expected_cat} 回复过短")
            print(
                f"      - 购物同步 [{expected_cat}]: agent={d['agent_id']}, "
                f"jev={d['route_decision']['latency_ms']}ms, reply={len(d['reply'])} 字"
            )

        # 4) 购物 SSE：route_decision -> status+ -> token+ -> done
        shop_events = []
        async with client.stream(
            "POST",
            "/api/chat/stream",
            json={"message": "七天无理由退货如果拆了外包装还能退吗？", "history": []},
        ) as resp:
            assert_true(resp.status_code == 200, f"购物 SSE 返回 {resp.status_code}")
            ev_name = ""
            async for line in resp.aiter_lines():
                if line.startswith("event:"):
                    ev_name = line[6:].strip()
                elif line.startswith("data:"):
                    shop_events.append((ev_name, json.loads(line[5:].strip())))

        shop_types = [t for t, _ in shop_events]
        assert_true(shop_types[0] == "route_decision", f"首事件非 route_decision: {shop_types[:3]}")
        assert_true("status" in shop_types, f"缺少 status 等待心跳事件: {shop_types[:5]}")
        assert_true("token" in shop_types, f"缺少 token 事件: {shop_types}")
        assert_true(shop_types[-1] == "done", f"尾事件非 done: {shop_types[-3:]}")
        assert_true("error" not in shop_types, f"SSE 含错误事件: {shop_events}")

        status_cnt = sum(1 for t in shop_types if t == "status")
        token_cnt = sum(1 for t in shop_types if t == "token")
        done_data = shop_events[-1][1]
        assert_true(done_data["category"] == "return_exchange", f"SSE 分类错误: {done_data['category']}")
        assert_true(len(done_data["reply"]) > 20, "SSE 最终回复为空")
        print(
            f"      - 购物 SSE 全链路: route_decision({done_data['category']}) -> "
            f"{status_cnt} status 心跳 -> {token_cnt} token chunks -> done ({len(done_data['reply'])} 字)"
        )
    print("      PASS")


async def main() -> None:
    try:
        test_agent_inheritance_and_contracts()
        test_security_and_validation()
        test_config_store_concurrency_and_migration()
        await test_client_pool_bounds()
        await test_jev_single_call_five_way()
        await test_http_endpoints_and_probes()
        await test_e2e_sync_and_stream()
        print("\nALL 7 SINGLE-CALL 5-WAY SMOKE SUITES PASSED.")
    finally:
        await http_pool.close_all()


if __name__ == "__main__":
    asyncio.run(main())
