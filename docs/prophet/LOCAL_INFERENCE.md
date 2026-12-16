# Local inference: Ollama, vLLM and LLMFit

Prophet can plan with models that run on the machine it runs on. Settings, Model providers has tabs for this:
**Ollama** and **vLLM** (installed and run by Prophet), and **Strata** (connected to, see below), each marked "Local". Research behind every choice below is in
`research_notes/Local LLM inference setup/` and `reports/Local LLM inference setup.md` (4 December 2026).

## Strata: connected, never started

Strata (the Strata desktop app, 0.2.31, with its own Qwen4 engine) is a third local provider. It is not an installer or a
runtime in this list: Prophet connects to the server the Strata app runs and never starts, stops or downloads for it.

- **Address**: `STRATA_BASE_URL`, default `http://127.0.0.1:18500`, the port OpenCode uses for Strata. Set it only if Strata
  serves elsewhere. `/v1` and a trailing slash are accepted.
- **Key**: `STRATA_API_KEY`, the bearer key the Strata server issues, in the process environment or the git-ignored `.env`.
  It changes when Strata restarts its engine, so update `.env` then. Prophet never prints it; the page shows only that a
  key is set.
- **Models and window**: read live from `/v1/models`. The window is the one the server reports (`context_length`, with
  `limit.context`, `max_model_len` or `meta.n_ctx` as fallbacks), so Prophet never guesses it. On 2026-12-16 the running
  model, `qwen4-35b-a3b-compact`, reported 262 144 tokens of context and 262 136 of output.
- **Catalogue id**: `strata/<model id>`; the prefix is stripped on the wire.
- **Switched on by you**: Strata is off until you switch it on in Settings, Model providers, Strata. The planner then
  uses it only while the server answers; a hosted provider is never silently replaced.
- **Thinking**: off for planner calls (`chat_template_kwargs.enable_thinking=false`, checked live: 0 reasoning tokens with
  it, 12 without).
- **Not a Qwen download for Ollama or vLLM**: Strata's Compact and Balanced files use a Strata-only architecture (`qwen4exp`)
  that Ollama and vLLM cannot load.

Status: `GET /api/local/strata` returns the state (`ok`, `unauthorised`, `down`, `error`), the endpoint, whether a key is set,
each model with its window, and a plain reason.

## What each tab does

1. **Detects the device**: OS, architecture, chip, memory, GPU backend (Metal, CUDA, ROCm or CPU), package managers and
   installed runtimes (`local_llm/device.py`).
2. **Installs the runtime** with the publisher's documented method for that device (`local_llm/installers.py`), as a
   background job with a live log and a Stop button:

   | Runtime | macOS (Apple silicon) | Linux | Windows |
   |---|---|---|---|
   | Ollama | `brew install ollama` (or the official script without Homebrew) | official `install.sh` (needs sudo; shown to run by hand when Prophet has none) | `OllamaSetup.exe`, no admin rights |
   | vLLM | vllm-metal `install.sh` (MLX backend, venv `~/.venv-vllm-metal`, Python 3.12, macOS 15+) | uv venv in `data/local_llm/vllm-venv` with the CUDA (`--torch-backend=auto`), ROCm or CPU wheel | not native: use WSL2, or Ollama |
   | LLMFit | `brew install alexsjones/llmfit/llmfit` (or the official script to `~/.local/bin`) | same | `winget install --exact --id AlexsJones.llmfit` |

3. **Runs the server.** Ollama: Prophet starts `ollama serve` with `OLLAMA_CONTEXT_LENGTH` (default 64K, choosable),
   because the OpenAI-compatible endpoint cannot set the context window per request. A server started elsewhere is used as
   it is and the page says so. vLLM serves one model per process: **Serve** on a model stops the running one, starts
   `vllm serve <repo> --max-model-len 65536 --served-model-name <repo> --structured-outputs-config '{"backend": "guidance", "disable_any_whitespace": true}'`
   and waits until `/v1/models` lists it. A model trained for a shorter window gets a YaRN `--hf-overrides` (Qwen3-30B-A3B:
   40 960 trained positions, factor 2.0 from 32 768).

   Why 64K: Prophet's hosted planner prompts averaged 25 531 tokens and reached 49 702 over 45 555 calls (2 to 4 December
   2026, measured); 11 % exceeded 32 768, which a local server refuses outright.
4. **Downloads models** by id, with byte progress: an Ollama tag (`qwen3:8b`) or a Hugging Face GGUF as
   `hf.co/<user>/<repo>:<quant>`; for vLLM a Hugging Face repo, downloaded into the shared Hugging Face cache before the
   server starts.
5. **LLMFit list.** `llmfit --json recommend --no-dashboard` ranked for this machine, filtered by use case, tool use,
   well-known publishers, comfortable fit and "has a build for this runtime", sortable by score, speed or size. Each row
   shows fit, estimated speed, memory needed against memory available, context and the score parts. One click downloads
   it; the id is resolved on the server:
   - Ollama: `ollama_name` when LLMFit knows one, else `hf.co/<first gguf_sources repo>:<quant>`. The quant is LLMFit's
     best GGUF quantisation, or the GGUF peer of its MLX pick, dropped to `Q4_K_M` when an 8-bit file would take more
     than 40 % of memory. A repo without that quant is retried without one, so Ollama picks the repo default.
   - vLLM: the Hugging Face repo, except GGUF repos (use Ollama) and, on Apple silicon, CUDA-only quantisations
     (bitsandbytes, GPTQ, AWQ, FP8).

## How the planner uses them

- A local model's catalogue id is `<provider>/<runtime id>` (`ollama/hf.co/unsloth/Qwen3-30B-A3B-GGUF:Q4_K_M`,
  `vllm/mlx-community/Qwen3-30B-A3B-4bit`); the prefix is stripped on the wire. The catalogue is read live, so a model a
  download just finished can be chosen at once in the model switcher.
- Readiness follows the server, not a key: the provider is ready while its server answers with at least one model. A
  vLLM model that is downloaded but not served is listed but cannot be chosen.
- A local provider is off until you download or serve a model with it, which switches it on. Hosted providers keep their
  place in the planner order; a local model is used when you choose it or when no hosted provider is ready.
- Transport differences: no key (a placeholder fills the header), 600 requests a minute, a 700-second first-token limit and three times the per-call time slices
  (a cold model loads first), answers capped at 8 192 tokens so prompt and answer fit the window, and thinking switched
  off when the planner asks for it (`chat_template_kwargs.enable_thinking=false` for vLLM, `reasoning_effort: none` for
  Ollama). Schema-bound answers are checked locally and repaired like any other provider's.

## Files

- `data/local_llm/models.json`: models Prophet downloaded or served, shown while a server is down.
- `data/local_llm/jobs/`: finished jobs with their logs. `data/local_llm/logs/ollama.log`, `vllm.log`: server logs.
- `data/local_llm/*_server.json`: the server Prophet started (pid, model, window), so Stop only stops its own.

## Licences

Model weights carry their own licences; read them on the model page on Hugging Face or Ollama. Check a model's licence before using its output
outside research. TimesFM 3's research-use gate in `ARCHITECTURE.md` section 5 is unchanged.

## Measured on the owner's device

See Mission 12 in `GOAL.md` for the install times, download sizes, server start times and the real mission run.
