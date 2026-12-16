"""Model providers Prophet can call: where each one lives, which env vars hold its keys, and which models it offers.

Motivation vs Logic
Motivation: NIM stays the default, but a person may want Claude, ChatGPT, Gemini, Grok, Matilda or FreeRouter for planning.
Each one needs its own keys, endpoint and model list, and Settings must show them one at a time, not as one long list.
Logic: one frozen ``Provider`` per vendor and one ``ModelInfo`` per model in ``CATALOG``. The catalog is the only list of
models Prophet offers: Settings, the planner and the usage page all read it. Every provider except Claude speaks the
OpenAI chat-completions wire format, so the single transport in ``transport.py`` serves all of them. Keys are read from
environment variables and the git-ignored ``.env``. Which providers and models are switched on, key checks and budgets
live in ``data/settings.json`` (see ``settings.py``). Values are never logged.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from collections.abc import Iterator, Mapping, Sequence

from ..config import load_dotenv_values

NIM_BASE_URL = "https://integrate.api.nvidia.com/v1"
NIM_DEFAULT_CHAIN: tuple[str, ...] = (
    "nvidia/nemotron-3-ultra-550b-a55b",
    "nvidia/nemotron-3.5-super-vl-120b-a12b",
    "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning",
    "poolside/laguna-xs-2.1",
    "z-ai/glm-5.3-flash",
)


@dataclass(frozen=True)
class ModelInfo:
    id: str                                # the id sent to the vendor
    provider: str                          # a key of PROVIDERS
    label: str                             # what a person reads


# The hosted model catalog, in planner order: providers in PROVIDERS order, models in the order listed here. Local models
# (Ollama, vLLM) are added at run time by ``CATALOG`` below, from local_llm/registry.py.
STATIC_CATALOG: tuple[ModelInfo, ...] = (
    ModelInfo("nvidia/nemotron-3-ultra-550b-a55b", "nim", "Nemotron 3 Ultra 550B"),
    ModelInfo("nvidia/nemotron-3.5-super-vl-120b-a12b", "nim", "Nemotron 3.5 Super VL 120B"),
    ModelInfo("nvidia/nemotron-3-nano-omni-30b-a3b-reasoning", "nim", "Nemotron 3 Nano Omni 30B (reasoning)"),
    ModelInfo("poolside/laguna-xs-2.1", "nim", "Poolside Laguna XS 2.1"),
    ModelInfo("z-ai/glm-5.3-flash", "nim", "GLM 5.3 Flash"),
    ModelInfo("claude-haiku-5-5", "claude", "Claude Haiku 5.5"),
    ModelInfo("claude-sonnet-5-5", "claude", "Claude Sonnet 5.5"),
    ModelInfo("claude-opus-5-5", "claude", "Claude Opus 5.5"),
    ModelInfo("claude-fable-5-2", "claude", "Claude Fable 5.2"),
    ModelInfo("gpt-6-luna", "openai", "GPT-6 Luna"),
    ModelInfo("gpt-6.1-terra", "openai", "GPT-6.1 Terra"),
    ModelInfo("gpt-6.2-sol", "openai", "GPT-6.2 Sol"),
    ModelInfo("gpt-6.2-astra", "openai", "GPT-6.2 Astra"),
    ModelInfo("gemini-3.5-flash", "gemini", "Gemini 3.5 Flash"),
    ModelInfo("gemini-3.6-flash", "gemini", "Gemini 3.6 Flash"),
    ModelInfo("gemini-3.7-flash", "gemini", "Gemini 3.7 Flash"),
    ModelInfo("gemini-3.8-flash", "gemini", "Gemini 3.8 Flash"),
    ModelInfo("gemini-3.1-flash-lite", "gemini", "Gemini 3.1 Flash-Lite"),
    ModelInfo("gemini-3.5-flash-lite", "gemini", "Gemini 3.5 Flash-Lite"),
    ModelInfo("grok-4.7", "grok", "Grok 4.7"),
    ModelInfo("grok-4.6", "grok", "Grok 4.6"),
    ModelInfo("grok-4.3", "grok", "Grok 4.3"),
    ModelInfo("matilda", "matilda", "Matilda"),
    # OpenRouter free models: the five that free-router lists as ready with text passed (docs/OPERATIONS.md, 2026-11-21).
    # The ":free" suffix is part of the id. Free models share one account-wide daily request allowance.
    ModelInfo("nvidia/nemotron-3.5-super-vl:free", "openrouter", "Nemotron 3.5 Super VL (free)"),
    ModelInfo("nvidia/nemotron-3-ultra-550b-a55b:free", "openrouter", "Nemotron 3 Ultra 550B (free)"),
    ModelInfo("nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free", "openrouter", "Nemotron 3 Nano Omni 30B (free, reasoning)"),
    ModelInfo("google/gemma-4-31b-it:free", "openrouter", "Gemma 4 31B IT (free, experimental)"),
    ModelInfo("google/gemma-4-26b-a4b-it:free", "openrouter", "Gemma 4 26B A4B IT (free, experimental)"),
    ModelInfo("recursive/flint-v1.0:free", "openrouter", "Flint V1.0 (free, experimental)"),
    ModelInfo("fr-auto", "freerouter", "FreeRouter auto"),
    ModelInfo("fr-fast", "freerouter", "FreeRouter fast"),
    ModelInfo("fr-quality", "freerouter", "FreeRouter quality"),
    ModelInfo("fr-code", "freerouter", "FreeRouter code"),
)
LOCAL_PROVIDERS = ("ollama", "vllm", "strata")


def _local_models() -> list[ModelInfo]:
    from ..local_llm.registry import catalog_id, listed
    out: list[ModelInfo] = []
    for name in LOCAL_PROVIDERS:
        try:
            out += [ModelInfo(catalog_id(name, rid), name, label) for rid, label in listed(name)]
        except Exception:                          # noqa: BLE001 - a broken local runtime never hides the hosted catalog
            continue
    return out


class _Catalog(Sequence):
    """The hosted catalog followed by the local models known right now. Read fresh on every iteration, so a model a pull
    just finished is plannable without a restart, and every module that imported CATALOG sees it."""

    def _all(self) -> list[ModelInfo]:
        return [*STATIC_CATALOG, *_local_models()]

    def __iter__(self) -> Iterator[ModelInfo]:
        return iter(self._all())

    def __len__(self) -> int:
        return len(self._all())

    def __getitem__(self, i):                      # type: ignore[override]
        return self._all()[i]


class _Models(Mapping):
    """id -> ModelInfo over the live catalog."""

    def _map(self) -> dict[str, ModelInfo]:
        return {m.id: m for m in CATALOG}

    def __getitem__(self, key: str) -> ModelInfo:
        for m in STATIC_CATALOG:
            if m.id == key:
                return m
        if key.split("/", 1)[0] in LOCAL_PROVIDERS:
            return self._map()[key]
        raise KeyError(key)

    def __contains__(self, key: object) -> bool:
        try:
            self[key]                              # type: ignore[index]
            return True
        except KeyError:
            return False

    def __iter__(self) -> Iterator[str]:
        return iter(self._map())

    def __len__(self) -> int:
        return len(self._map())


CATALOG = _Catalog()
MODELS = _Models()


def catalog_ids(provider: str) -> tuple[str, ...]:
    return tuple(m.id for m in STATIC_CATALOG if m.provider == provider)


@dataclass(frozen=True)
class Provider:
    name: str                              # stable id used in settings and the API: nim, claude, openai, gemini, grok, matilda, openrouter, freerouter
    label: str                             # what a person reads in Settings
    key_list_var: str                      # env var holding one key or a comma list
    key_prefix: str | None                 # env prefix for indexed keys: <prefix>_1 .. <prefix>_9 (multi-key providers only)
    base_url: str | None                   # fixed endpoint; None means it must come from base_url_var
    base_url_var: str | None = None        # env var that supplies or overrides the endpoint
    default_models: tuple[str, ...] = ()   # the catalog's model ids for this provider, in order
    probe_model: str | None = None         # cheapest model for a key test; defaults to the last model in the list
    nim_extras: bool = False               # NIM-only request fields (chat_template_kwargs, GLM reasoning_effort)
    token_param: str = "max_tokens"        # OpenAI's newer models need max_completion_tokens
    send_temperature: bool = True          # reasoning-model endpoints reject a custom temperature
    schema_mode: str = "json_schema"       # "prompt": no response_format; the schema goes into the prompt and is checked locally
    silence_s: float | None = None         # longest wait for the first or next bytes before the model is treated as hung and the call moves on
    key_aliases: tuple[str, ...] = ()      # other names read the same way (list and indexed); the primary name is written
    rpm: int | None = None                 # requests per minute allowed per key; None uses the transport default (30)
    extra_headers: tuple[tuple[str, str], ...] = ()   # fixed request headers the vendor asks for, e.g. OpenRouter's X-Title
    # True when the vendor's limit belongs to the account, not the key (OpenRouter: more keys do not add capacity). All keys then
    # share one pacing window and one cooldown per model, so four keys never send four times the allowed rate.
    shared_quota: bool = False
    local: bool = False                    # a server on this machine (Ollama, vLLM, Strata): models found at run time
    local_key: bool = False                # a local server that does check a key (Strata): the key is sent, not a placeholder
    max_tokens_cap: int | None = None      # largest answer to ask for; a local server's window holds prompt and answer
    schema_expand: bool = False            # rewrite root if/then rules as anyOf branches (grammar engines that ignore if/then)
    schema_drop: frozenset = frozenset()   # schema keywords the server is known to refuse, stripped before the first try

    def wire(self, model: str) -> str:
        """The id sent on the wire: a local model's catalog id without its provider prefix."""
        if self.local and model.startswith(f"{self.name}/"):
            return model[len(self.name) + 1:]
        return model

    @property
    def multi_key(self) -> bool:
        return self.key_prefix is not None

    @property
    def key_hint(self) -> str:
        if self.multi_key:
            return f"{self.key_list_var} and {self.key_prefix}_1..9"
        return self.key_list_var

    def resolve_base_url(self, environ: Mapping[str, str] | None = None) -> str | None:
        if self.local:
            from ..local_llm import ollama, strata, vllm
            root = {"ollama": ollama.base_url, "vllm": vllm.base_url, "strata": strata.base_url}[self.name]()
            return root + "/v1"
        env = _environ(environ)
        if self.base_url_var and env.get(self.base_url_var, "").strip():
            return env[self.base_url_var].strip().rstrip("/")
        return self.base_url

    def models(self, environ: Mapping[str, str] | None = None) -> tuple[str, ...]:
        """The catalog's model ids for this provider. The catalog is the only source; there is no per-provider override.
        A local provider's models are the ones its server can answer with right now (its chain)."""
        if self.local:
            from ..local_llm.registry import catalog_id, live
            return tuple(catalog_id(self.name, rid) for rid in (live(self.name) or []))
        return self.default_models

    def probe_target(self, environ: Mapping[str, str] | None = None) -> str:
        if self.probe_model:
            return self.probe_model
        chain = self.models(environ)
        return chain[-1] if chain else ""

    def usable(self, environ: Mapping[str, str] | None = None) -> bool:
        """Endpoint and model list are known. Keys are checked separately."""
        if self.local:
            return bool(self.models(environ))
        return bool(self.resolve_base_url(environ)) and bool(self.models(environ))


PROVIDERS: dict[str, Provider] = {
    "nim": Provider(
        name="nim", label="NIM", key_list_var="NVIDIA_NIM_API_KEYS", key_prefix="NVIDIA_NIM_API_KEY",
        base_url=NIM_BASE_URL, default_models=NIM_DEFAULT_CHAIN, probe_model="poolside/laguna-xs-2.1",
        nim_extras=True,
        # Measured 2026-12-04 on nemotron-3-ultra: NIM's decoder takes the planner schema but does not enforce its if/then rule
        # ("a call_tool plan carries args"). With the model tempted to leave args out, 10 of 10 replies omitted them as sent and
        # 10 of 10 were valid with the rule written as anyOf branches. In the day's logs 1 256 of 1 449 local refusals were that
        # missing args, each one a repeat call into a rate-limited free tier (53 % of attempts were already HTTP 429).
        schema_expand=True,
    ),
    # Anthropic's OpenAI-compatible endpoint (verified 2026-11-21, platform.claude.com/docs/en/api/openai-sdk). Sonnet 5.5
    # and later reject any temperature below 1 with a 400, so temperature is not sent. Schema is checked locally (prompt
    # mode): the compatibility layer accepts json_schema strict, but its docs say strict tool schemas are ignored.
    # The probe is Haiku, the cheapest Claude in the catalog.
    "claude": Provider(
        name="claude", label="Claude", key_list_var="ANTHROPIC_API_KEY", key_prefix=None,
        base_url="https://api.anthropic.com/v1", default_models=catalog_ids("claude"), probe_model="claude-haiku-5-5",
        send_temperature=False, schema_mode="prompt",
    ),
    # OpenAI (verified 2026-11-21, developers.openai.com model pages). GPT-6 models are reasoning models: chat completions
    # takes max_completion_tokens and the pages say to omit temperature. The probe is GPT-6 Luna, the smallest in the catalog.
    "openai": Provider(
        name="openai", label="ChatGPT", key_list_var="OPENAI_API_KEY", key_prefix=None,
        base_url="https://api.openai.com/v1", default_models=catalog_ids("openai"), probe_model="gpt-6-luna",
        token_param="max_completion_tokens", send_temperature=False,
    ),
    # Google AI Studio. Keys are GOOGLE_API_KEY (list) or GOOGLE_API_KEY_1..9; GEMINI_API_KEY_n is also read, as free-router uses it.
    # Quotas apply per Google project, so keys from different projects add capacity. The probe is the 3.1 Flash-Lite model.
    "gemini": Provider(
        name="gemini", label="Gemini", key_list_var="GOOGLE_API_KEY", key_prefix="GOOGLE_API_KEY",
        key_aliases=("GEMINI_API_KEY",),
        base_url="https://generativelanguage.googleapis.com/v1beta/openai", default_models=catalog_ids("gemini"),
        probe_model="gemini-3.5-flash-lite",     # verified 200 in the one-call check; 3.1-flash-lite gave 403
        # Measured 2026-11-21: gemini-3.5-flash often sent no byte for 45-60 s while 3.1-flash-lite answered in 1-2 s. A hung model
        # is passed over after 35 s and goes last for ten minutes, so the call reaches a model that answers.
        silence_s=35.0,
        # Measured 2026-11-21 (gemini-3.1-flash-lite, 3 of 3 calls): with response_format json_schema the free-form `args` object of
        # the plan schema comes back as {} every time; with the schema in the prompt and a local check it carries the code.
        schema_mode="prompt",
    ),
    # xAI (verified 2026-11-21, docs.x.ai): Bearer auth at https://api.x.ai/v1; chat completions documents tools and
    # response_format json_schema. Streaming on the raw endpoint is not stated in the docs; confirm live.
    "grok": Provider(
        name="grok", label="Grok", key_list_var="XAI_API_KEY", key_prefix=None,
        base_url="https://api.x.ai/v1", default_models=catalog_ids("grok"), probe_model="grok-4.3",
    ),
    "matilda": Provider(
        # Motivation: Maincode's Matilda is OpenAI-compatible at this endpoint with a Bearer "mc_live_" key and one model id.
        # Logic: MATILDA_BASE_URL overrides the verified default. Matilda rejects sampling controls (temperature, top_p,
        # stop) and reasoning_effort, so no temperature is sent. Live-verified 2026-11-21: stream_options is accepted.
        # Sources: FreeRouter docs/API_CONTRACTS.md and src/lib/providers/openai.ts (buildMatildaBody).
        name="matilda", label="Matilda", key_list_var="MATILDA_API_KEY", key_prefix="MATILDA_API_KEY",
        base_url="https://matilda.maincode.com/api/v1", base_url_var="MATILDA_BASE_URL", default_models=catalog_ids("matilda"),
        send_temperature=False,
        # Measured 2026-12-04: with a json_schema response_format, a schema whose "allOf" holds two or more entries gets
        # {"error": {"message": "upstream error"}} inside a 200 stream, on every key, every time (one entry, or none, is
        # fine). The planner schema has two if/then rules, so every planner call became HTTP 502, every key cooled, and the
        # mission stopped at its first step ("nim-exhausted: matilda: HTTP 502"). The keyword is dropped from the wire body;
        # the reply is still checked against the full schema locally, so the rules are enforced, not lost.
        schema_drop=frozenset({"allOf"}),
        # Dropping the rules left the planner free to omit "args" on a call_tool plan: 5 of 10 replies valid on the real planner
        # request, and about 190 local refusals in the gold notebook's logs. The same rules written as anyOf branches
        # (expand_conditionals) are accepted by Matilda and decoded: 10 of 10 valid, measured 2026-12-04.
        schema_expand=True,
        # Measured 2026-12-04: max_tokens above 32768 is HTTP 400 "max_tokens must not be greater than 32768".
        max_tokens_cap=32768,
    ),
    # OpenRouter (openrouter.ai/api/v1, OpenAI chat-completions, Bearer auth). Keys: OPEN_ROUTER_API_KEY_1..9, the names
    # free-router and .env use. Free models are listed with a ":free" suffix and share one account-wide daily request
    # allowance, so rotating keys adds per-minute capacity, not daily quota. free-router records JSON Schema as unavailable
    # on several of these models, so schema is checked locally (prompt mode). X-Title names the app; HTTP-Referer is optional
    # and is not sent. The rpm of 20 is free-router's documented per-key limit (docs/QUOTA_ROUTING.md).
    # Sources: free-router src/lib/providers/openai.ts (headers), docs/QUOTA_ROUTING.md (limits), docs/OPERATIONS.md (models).
    "openrouter": Provider(
        name="openrouter", label="OpenRouter", key_list_var="OPEN_ROUTER_API_KEY", key_prefix="OPEN_ROUTER_API_KEY",
        base_url="https://openrouter.ai/api/v1", default_models=catalog_ids("openrouter"),
        probe_model="nvidia/nemotron-3.5-super-vl:free", schema_mode="prompt", rpm=20,
        extra_headers=(("X-Title", "Prophet"),), shared_quota=True,
    ),
    # FreeRouter (free-router-olive.vercel.app): a self-hosted OpenAI-compatible gateway in front of several upstream
    # vendors. One key (sk-fr-...) from FREEROUTE_API_KEY; the endpoint is fixed and FREEROUTE_BASE_URL overrides it.
    # Live-verified 2026-11-21: each alias answers HTTP 200 with a streamed completion. The gateway rejects unknown body
    # fields with 400, so only the standard chat fields are sent (the shared transport body is exactly that). Its stream
    # can fail after HTTP 200 with an error frame; transport.py reads that frame and classifies it.
    # Sources: free-router src/lib/validation.ts, src/lib/models/catalog.ts, src/lib/http.ts (audited 2026-11-21).
    "freerouter": Provider(
        name="freerouter", label="FreeRouter", key_list_var="FREEROUTE_API_KEY", key_prefix=None,
        base_url="https://free-router-olive.vercel.app/v1", base_url_var="FREEROUTE_BASE_URL",
        default_models=catalog_ids("freerouter"), probe_model="fr-fast",
    ),
    # Local servers (Mission 12). OpenAI-compatible chat completions on this machine, no key. Ollama documents
    # response_format; schema is still checked locally, and a model that ignores it is repaired like any other. A cold local
    # model loads for tens of seconds before its first token, so the silence limit is long; pacing is not a vendor quota.
    "ollama": Provider(
        name="ollama", label="Ollama", key_list_var="OLLAMA_API_KEY", key_prefix=None, base_url=None,
        local=True, rpm=600, silence_s=700.0, max_tokens_cap=8192, schema_expand=True,
    ),
    # vLLM serves one model per process with a fixed window (--max-model-len); prompt plus max_tokens must fit inside it.
    "vllm": Provider(
        name="vllm", label="vLLM", key_list_var="VLLM_API_KEY", key_prefix=None, base_url=None,
        local=True, rpm=600, silence_s=700.0, max_tokens_cap=8192, schema_expand=True,
        # Measured 2026-12-04 (vllm-metal 0.34.0.dev, guidance backend): the planner schema's if/then gave HTTP 400
        # "Unimplemented keys" on every call until the transport reshaped it, so they are dropped before the first try.
        schema_drop=frozenset({"if", "then", "else"}),
    ),
    # Strata (Strata desktop app, its own Qwen4 engine). Prophet connects to the running server and never starts it. The
    # server checks a bearer key (STRATA_API_KEY), so it is sent rather than a placeholder. Its window is the server's own
    # report (local_llm/strata.py), so the planner's window check needs no Prophet-side number.
    "strata": Provider(
        name="strata", label="Strata", key_list_var="STRATA_API_KEY", key_prefix=None, base_url=None,
        local=True, local_key=True, rpm=600, silence_s=700.0, max_tokens_cap=8192, schema_expand=True,
    ),
}
DEFAULT_PROVIDER = "nim"


def get_provider(name: str) -> Provider:
    try:
        return PROVIDERS[name]
    except KeyError:
        raise ValueError(f"unknown provider {name!r}; choose one of {', '.join(PROVIDERS)}") from None


def model_info(model_id: str) -> ModelInfo:
    try:
        return MODELS[model_id]
    except KeyError:
        raise ValueError(f"unknown model {model_id!r}") from None


def _environ(environ: Mapping[str, str] | None) -> Mapping[str, str]:
    if environ is None:
        return {**load_dotenv_values(), **os.environ}
    return environ


def load_provider_keys(provider: Provider, environ: Mapping[str, str] | None = None) -> list[str]:
    """The provider's keys: the comma/space list first, then indexed names for multi-key providers. De-duplicated, order
    kept. The process environment wins over the git-ignored .env file. Values are returned, never printed.
    This is the lower-level loader; the usable (non-invalid) keys come from ``Settings.usable_keys``."""
    import re
    env = _environ(environ)
    raw: list[str] = []
    for name in (provider.key_list_var, *provider.key_aliases):
        raw += re.split(r"[,\s]+", env.get(name, ""))
    for prefix in (provider.key_prefix, *provider.key_aliases):
        if prefix and provider.multi_key:
            raw += [env.get(f"{prefix}_{i}", "") for i in range(1, 10)]
    return list(dict.fromkeys(k.strip() for k in raw if k and k.strip()))


def active_provider_name(data_root: Path | None = None, environ: Mapping[str, str] | None = None) -> str:
    """The provider the planner uses by default: the first enabled, ready provider in catalog order (see Settings)."""
    from ..settings import Settings
    return Settings(data_root=data_root).active_provider(environ)


def planner_problem(data_root: Path | None = None, environ: Mapping[str, str] | None = None) -> str | None:
    """Why the planner cannot run with the current Settings, in words a person can act on. None when it can."""
    from ..settings import Settings
    return Settings(data_root=data_root).planner_problem(environ=environ)
