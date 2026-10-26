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
    if config.llm_provider.strip().lower() != "openai":
        raise LLMConfigurationError("Structured model calls require LLM_PROVIDER=openai.")
    if not config.openai_api_key:
        raise LLMConfigurationError("OPENAI_API_KEY is required when LLM_PROVIDER=openai.")
    if not config.openai_model:
        raise LLMConfigurationError("OPENAI_MODEL is required when LLM_PROVIDER=openai.")

    try:
        if client is None:
            from openai import OpenAI

            client = OpenAI(api_key=config.openai_api_key)
        response = client.responses.parse(
            model=config.openai_model,
            input=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
            ],
            text_format=output_model,
        )
    except Exception as exc:
        raise LLMProviderError("The configured model provider request failed.") from exc

    parsed = getattr(response, "output_parsed", None)
    if parsed is None:
        raise LLMResponseError("The model did not return structured output.")
    try:
        return output_model.model_validate(parsed)
    except ValidationError as exc:
        raise LLMResponseError("The model response did not match the required schema.") from exc
