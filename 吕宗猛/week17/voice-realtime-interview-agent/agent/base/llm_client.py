"""Reusable structured-output client for OpenAI-compatible chat providers."""
import json
import logging

from openai import OpenAI

logger = logging.getLogger(__name__)


class LLMClient:
    """Run a typed structured-output task against an OpenAI-compatible provider."""

    def __init__(self, *, model: str, api_key: str, base_url: str = ""):
        self.model = model
        self.api_key = api_key
        self.base_url = base_url or "https://api.openai.com/v1"

    @staticmethod
    def _content(prompt: str, input_content):
        if not input_content:
            return prompt or "请按要求完成任务。"
        parts = []
        for item in input_content:
            if not isinstance(item, dict):
                continue
            kind = item.get("type")
            if kind == "input_text":
                parts.append({"type": "text", "text": str(item.get("text") or "")})
            elif kind == "input_image":
                url = item.get("image_url") or ""
                if url:
                    parts.append({"type": "image_url", "image_url": {"url": url}})
        return parts or (prompt or "请按要求完成任务。")

    @staticmethod
    def _extract_json(text: str):
        text = (text or "").strip()
        if not text:
            return None
        try:
            return json.loads(text)
        except Exception:
            pass
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            try:
                return json.loads(text[start:end + 1])
            except Exception:
                return None
        return None

    def run_structured(self, *, name: str, instructions: str, output_type, prompt: str = "", input_content=None):
        """Run one structured-output task synchronously through Chat Completions."""
        if not self.api_key:
            raise ValueError("OPENAI_API_KEY not configured")

        schema = output_type.model_json_schema()
        tool_name = "emit_structured_output"
        client = OpenAI(api_key=self.api_key, base_url=self.base_url)
        messages = [
            {"role": "system", "content": instructions},
            {"role": "user", "content": self._content(prompt, input_content)},
        ]
        last_error = "模型没有返回可解析的结构化结果"

        for attempt in range(2):
            request_kwargs = {}
            if self.model.startswith("workbuddy/") or "127.0.0.1:3425" in self.base_url:
                request_kwargs["reasoning_effort"] = "low" if attempt == 0 else "none"
            try:
                response = client.chat.completions.create(
                    model=self.model,
                    messages=messages,
                    tools=[{
                        "type": "function",
                        "function": {
                            "name": tool_name,
                            "description": f"Return the complete structured result for {name}.",
                            "parameters": schema,
                            "strict": True,
                        },
                    }],
                    tool_choice={"type": "function", "function": {"name": tool_name}},
                    max_tokens=32768,
                    **request_kwargs,
                )
            except Exception as exc:
                last_error = f"模型调用失败：{exc}"
                logger.warning("LLM structured output attempt %s failed: %s", attempt + 1, exc)
                if attempt == 1:
                    raise
                continue

            message = response.choices[0].message
            finish_reason = response.choices[0].finish_reason
            data = None
            for call in (message.tool_calls or []):
                if call.function and call.function.name == tool_name:
                    data = self._extract_json(call.function.arguments)
                    break
            if data is None:
                data = self._extract_json(message.content or "")
            if data is not None:
                return output_type.model_validate(data)

            content_text = message.content or ""
            last_error = f"模型没有返回可解析的结构化结果（finish_reason={finish_reason}，正文长度={len(content_text)}）"
            logger.warning("LLM structured output attempt %s empty: finish_reason=%s content_len=%s", attempt + 1, finish_reason, len(content_text))

        raise ValueError(last_error)
