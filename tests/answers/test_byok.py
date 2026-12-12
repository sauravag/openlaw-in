"""The adapter a user's own key drives, and how its failures are named.

Past their free questions, every model call for a user's question -- query
rewrite, the answer, the crisis classifier -- runs on their key and their
chosen model. Two things here matter more than the plumbing:

- Their key's failures must say whose they are. "Something went wrong" after
  a revoked key or an empty OpenRouter balance sends people looking for a
  bug in OpenLaw; the right message sends them to their own settings.
- Only OpenRouter's errors count. The retriever talks to Qdrant over HTTP
  too, and a Qdrant failure is not the user's key's fault.
"""

from __future__ import annotations

import httpx
import pytest

from openlaw.answers.byok import ProviderKeyError, build_user_llm
from openlaw.answers.models import ModelRole


def _status_error(status: int, url: str = "https://openrouter.ai/api/v1/chat/completions"):
    request = httpx.Request("POST", url)
    return httpx.HTTPStatusError(
        "boom", request=request, response=httpx.Response(status, request=request)
    )


class _Recorder:
    def __init__(self, error: Exception | None = None) -> None:
        self.error, self.bodies = error, []

    def post(self, url, headers, json):
        self.bodies.append({"url": url, "headers": headers, "json": json})
        if self.error:
            raise self.error
        request = httpx.Request("POST", url)
        return httpx.Response(
            200,
            request=request,
            json={
                "model": json["model"],
                "choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            },
        )


class TestTheUsersModelServesEveryRole:
    def test_all_three_roles_use_their_model(self) -> None:
        llm = build_user_llm("sk-or-v1-x", "mistralai/mistral-nemo", False, client=_Recorder())

        for role in ModelRole:
            assert llm.registry.for_role(role) == "mistralai/mistral-nemo"

    def test_requests_carry_their_key_and_pin_providers(self) -> None:
        client = _Recorder()
        llm = build_user_llm("sk-or-v1-theirs", "m/x", True, client=client)

        llm.adapter.complete("m/x", "sys", [{"role": "user", "content": "q"}], {"type": "object"}, 32)

        sent = client.bodies[0]
        assert sent["headers"]["Authorization"] == "Bearer sk-or-v1-theirs"
        assert sent["json"]["provider"] == {"require_parameters": True}
        assert sent["json"]["model"] == "m/x"

    def test_reasoning_is_omitted_for_a_model_that_rejects_it(self) -> None:
        client = _Recorder()
        llm = build_user_llm("sk-or-v1-x", "mistralai/mistral-nemo", False, client=client)

        llm.adapter.complete("mistralai/mistral-nemo", "s", [{"role": "user", "content": "q"}], None, 8)

        assert "reasoning" not in client.bodies[0]["json"]


class TestFailuresAreNamed:
    @pytest.mark.parametrize(
        ("status", "kind"),
        [(401, "rejected"), (403, "rejected"), (402, "no_credit"), (429, "rate_limited")],
    )
    def test_openrouter_refusals_become_key_errors(self, status: int, kind: str) -> None:
        llm = build_user_llm("sk-or-v1-x", "m/x", True, client=_Recorder(_status_error(status)))

        with pytest.raises(ProviderKeyError) as caught:
            llm.adapter.complete("m/x", "s", [{"role": "user", "content": "q"}], None, 8)

        assert caught.value.kind == kind

    def test_an_openrouter_outage_is_not_blamed_on_the_key(self) -> None:
        llm = build_user_llm("sk-or-v1-x", "m/x", True, client=_Recorder(_status_error(503)))

        with pytest.raises(httpx.HTTPStatusError):
            llm.adapter.complete("m/x", "s", [{"role": "user", "content": "q"}], None, 8)

    def test_the_key_is_not_in_the_error(self) -> None:
        llm = build_user_llm(
            "sk-or-v1-supersecret", "m/x", True, client=_Recorder(_status_error(401))
        )

        with pytest.raises(ProviderKeyError) as caught:
            llm.adapter.complete("m/x", "s", [{"role": "user", "content": "q"}], None, 8)

        assert "supersecret" not in str(caught.value)
        assert "supersecret" not in repr(caught.value)
