import json
from typing import TypeVar

from pydantic import BaseModel

from src.config import Settings

ModelT = TypeVar("ModelT", bound=BaseModel)


def build_agent(name: str, instructions: list[str], settings: Settings, **kwargs):
    from agno.agent import Agent

    return Agent(
        name=name,
        model=settings.create_gemini_model(),
        instructions=instructions,
        retries=0,
        **kwargs,
    )


def parse_structured_response(response: object, schema: type[ModelT]) -> ModelT:
    content = getattr(response, "content", response)
    if isinstance(content, schema):
        return content
    if isinstance(content, BaseModel):
        return schema.model_validate(content.model_dump())
    if isinstance(content, dict):
        return schema.model_validate(content)
    if isinstance(content, str):
        candidate = content.strip()
        if candidate.startswith("```"):
            candidate = candidate.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        try:
            return schema.model_validate_json(candidate)
        except ValueError as error:
            raise ValueError(f"{schema.__name__} response was not valid structured JSON.") from error
    try:
        return schema.model_validate(json.loads(str(content)))
    except (TypeError, ValueError) as error:
        raise ValueError(f"Unable to parse {schema.__name__} from the agent response.") from error
