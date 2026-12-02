import pytest
from pydantic import BaseModel, ConfigDict

from app.llm import llm


class ResponseShape(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answer: int


def test_repairs_invalid_json_and_validates_fenced_retry():
    replies = iter(['{"answer":', '```json\n{"answer": 7}\n```'])
    received = []

    def generate(instructions, data, name, schema):
        received.append(instructions)
        assert schema["properties"]["answer"]["type"] == "integer"
        return next(replies)

    assert llm.LLM(generate).structured(ResponseShape, "Use schema.", "data").answer == 7
    assert "json_invalid" in received[1]


def test_refuses_typed_or_unexpected_fields_after_retry():
    replies = iter(['{"answer": "7"}', '{"answer": 7, "invented": true}'])
    with pytest.raises(llm.LLMError, match="after a retry"):
        llm.LLM(lambda *_: next(replies)).structured(ResponseShape, "", "")


@pytest.mark.parametrize("provider", ["ollama", "groq", "gemini"])
def test_providers_request_native_json_schema(monkeypatch, provider):
    monkeypatch.setenv("LLM_PROVIDER", provider)
    monkeypatch.setenv("LLM_MODEL", "")
    monkeypatch.setenv("GROQ_API_KEY", "free-test-key")
    monkeypatch.setenv("GEMINI_API_KEY", "free-test-key")

    def fake_post(selected, url, body, headers=None):
        assert selected == provider
        expected = ResponseShape.model_json_schema()
        if provider == "ollama":
            assert url.endswith("/api/chat") and body["format"] == expected and not body["stream"]
            return {"message": {"content": '{"answer": 4}'}}
        if provider == "groq":
            assert body["response_format"]["json_schema"] == {"name": "ResponseShape", "strict": True, "schema": expected}
            return {"choices": [{"message": {"content": '{"answer": 4}'}}]}
        assert body["generationConfig"] == {"responseMimeType": "application/json", "responseJsonSchema": expected}
        assert headers == {"x-goog-api-key": "free-test-key"}
        return {"candidates": [{"content": {"parts": [{"text": '{"answer": 4}'}]}}]}

    monkeypatch.setattr(llm, "_post", fake_post)
    assert llm.from_env().structured(ResponseShape, "Schema.", "Data.").answer == 4
