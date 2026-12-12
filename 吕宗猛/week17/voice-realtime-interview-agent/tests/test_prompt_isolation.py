from agent.realtime_interviewer_prompt import build_instructions


def test_private_points_excluded_from_voice():
    prompt = build_instructions("开发岗", [{"question": "如何验证？", "focus": "测试", "expected_points": ["PRIVATE-POINT-987"]}])
    assert "如何验证？" in prompt
    assert "PRIVATE-POINT-987" not in prompt
