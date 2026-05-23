from __future__ import annotations

import json
from typing import Any

from obify.core.settings import PlanningSettings
from obify.planning.development.agent.diagnostics import (
    error_diagnostic,
    input_diagnostic,
    raw_diagnostic,
    write_diagnostic,
)
from obify.planning.development.agent.parser import (
    agent_response_text,
    developed_script_from_json,
)
from obify.planning.development.agent.normalizer import normalize_developed_script_budgets
from obify.planning.development.agent.prompts import (
    agent_input,
    build_story_development_messages,
    repair_agent_input,
)
from obify.planning.development.agent.runtime import (
    StoryDevelopmentAgentError,
    build_story_development_agent,
)
from obify.planning.development.agent.validator import (
    validate_developed_script,
    validate_rendered_script,
)
from obify.planning.development.models import DevelopedScript, StoryDevelopmentRequest
from obify.planning.development.agent.providers import (
    build_story_development_chat_model,
    check_story_development_readiness,
)


class LangChainStoryDevelopmentAgent:
    """Develops raw story files into Obify scripts through LangChain."""

    def __init__(
        self,
        settings: PlanningSettings,
        chat_model: Any | None = None,
        agent: Any | None = None,
    ):
        self.settings = settings
        self._chat_model = chat_model
        self._agent = agent

    def develop(self, request: StoryDevelopmentRequest) -> DevelopedScript:
        attempts: list[dict[str, Any]] = []
        cache_dir = request.path.parent / "cache" / "development"
        current_input = agent_input(request, self.settings)
        write_diagnostic(cache_dir, "development.input.json", input_diagnostic(self.settings, current_input))

        errors = check_story_development_readiness(self.settings)
        if errors and self._agent is None and self._chat_model is None:
            message = "; ".join(issue.message for issue in errors if issue.level == "error")
            write_diagnostic(cache_dir, "development.error.json", error_diagnostic(self.settings, attempts, message))
            raise StoryDevelopmentAgentError(message)

        max_attempts = self.settings.max_repair_attempts + 1
        for attempt_number in range(max_attempts):
            response = self._invoke(current_input)
            payload = agent_response_text(response)
            attempt = {
                "attempt": attempt_number,
                "kind": "initial" if attempt_number == 0 else "repair",
                "response_text": payload,
            }
            attempts.append(attempt)
            try:
                developed = developed_script_from_json(payload, request=request, settings=self.settings)
            except (TypeError, ValueError, json.JSONDecodeError) as exc:
                attempt["status"] = "invalid_json"
                attempt["error"] = str(exc)
                if attempt_number + 1 < max_attempts:
                    current_input = repair_agent_input(
                        request,
                        payload=payload,
                        errors=[str(exc)],
                        settings=self.settings,
                    )
                    continue
                message = "LLM story developer returned invalid JSON for the Obify script schema"
                write_diagnostic(cache_dir, "development.error.json", error_diagnostic(self.settings, attempts, message))
                raise StoryDevelopmentAgentError(message) from exc

            developed = normalize_developed_script_budgets(developed, settings=self.settings)
            validation_errors = validate_developed_script(developed, settings=self.settings)
            if validation_errors:
                attempt["status"] = "invalid_schema"
                attempt["error"] = "; ".join(validation_errors)
                if attempt_number + 1 < max_attempts:
                    current_input = repair_agent_input(
                        request,
                        payload=payload,
                        errors=validation_errors,
                        settings=self.settings,
                    )
                    continue
                message = "; ".join(validation_errors)
                write_diagnostic(cache_dir, "development.error.json", error_diagnostic(self.settings, attempts, message))
                raise StoryDevelopmentAgentError(message)

            script_errors = validate_rendered_script(developed, request=request)
            if script_errors:
                attempt["status"] = "invalid_script"
                attempt["error"] = "; ".join(script_errors)
                if attempt_number + 1 < max_attempts:
                    current_input = repair_agent_input(
                        request,
                        payload=payload,
                        errors=script_errors,
                        settings=self.settings,
                    )
                    continue
                message = "; ".join(script_errors)
                write_diagnostic(cache_dir, "development.error.json", error_diagnostic(self.settings, attempts, message))
                raise StoryDevelopmentAgentError(message)

            attempt["status"] = "ok"
            write_diagnostic(cache_dir, "development.raw.json", raw_diagnostic(self.settings, attempts))
            return developed

        raise StoryDevelopmentAgentError("story development exhausted repair attempts")

    def _invoke(self, current_input: dict[str, Any]) -> Any:
        if self._agent is not None:
            return self._agent.invoke(current_input)
        agent = build_story_development_agent(self._model())
        return agent.invoke(current_input)

    def _model(self) -> Any:
        if self._chat_model is not None:
            return self._chat_model
        return build_story_development_chat_model(self.settings)


__all__ = [
    "LangChainStoryDevelopmentAgent",
    "StoryDevelopmentAgentError",
    "build_story_development_messages",
]
