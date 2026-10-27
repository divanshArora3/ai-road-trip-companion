import json
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from app.config import Settings, settings


StructuredModel = TypeVar("StructuredModel", bound=BaseModel)


class LLMError(RuntimeError):
    """Base error for safe, user-independent LLM failures."""


class LLMConfigurationError(LLMError):
    pass


class LLMProviderError(LLMError):
    pass


class LLMResponseError(LLMError):
    pass


def generate_structured(
    output_model: type[StructuredModel],
    *,
    system_prompt: str,
    payload: dict,
    config: Settings | None = None,
    client=None,
) -> StructuredModel:
    """Request a Pydantic-validated structured response from the configured provider."""
    config = config or settings
    provider = config.llm_provider.strip().lower()
    if provider != "groq":
        raise LLMConfigurationError("Structured model calls require LLM_PROVIDER=groq.")
    api_key, model = config.groq_api_key, config.groq_model
    key_env, model_env = "GROQ_API_KEY", "GROQ_MODEL"
    if not api_key:
        raise LLMConfigurationError(f"{key_env} is required when LLM_PROVIDER={provider}.")
    if not model:
        raise LLMConfigurationError(f"{model_env} is required when LLM_PROVIDER={provider}.")

    try:
        if client is None:
            from openai import OpenAI

            client = OpenAI(
                api_key=api_key,
                base_url="https://api.groq.com/openai/v1",
            )
        response = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": (
                    f"{system_prompt}\nReturn JSON matching this schema:\n"
                    f"{json.dumps(output_model.model_json_schema(), ensure_ascii=False)}"
                )},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
            ],
            response_format={"type": "json_object"},
        )
        choices = getattr(response, "choices", None) or []
        parsed = getattr(getattr(choices[0], "message", None), "content", None) if choices else None
    except Exception as exc:
        raise LLMProviderError("The configured model provider request failed.") from exc

    if parsed is None:
        raise LLMResponseError("The model did not return structured output.")
    try:
        if isinstance(parsed, str):
            return output_model.model_validate_json(parsed)
        return output_model.model_validate(parsed)
    except (ValidationError, ValueError) as exc:
        raise LLMResponseError("The model response did not match the required schema.") from exc
