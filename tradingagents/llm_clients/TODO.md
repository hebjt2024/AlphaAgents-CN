# LLM Clients - Consistency Improvements

## Done

- `validate_model()` is called in `create_llm_client()` via `_warn_if_model_unknown()`;
  unknown models produce a warning (not an error), since arbitrary OpenAI-compatible
  endpoints / third-party providers (e.g. MiniMax) are supported.

## Issues to Fix

### 1. Inconsistent parameter handling
| Client | API Key Param | Special Params |
|--------|---------------|----------------|
| OpenAI | `api_key` | `reasoning_effort` |
| Anthropic | `api_key` | `thinking_config` → `thinking` |
| Google | `google_api_key` | `thinking_budget` |

**Fix:** Standardize with unified `api_key` that maps to provider-specific keys

### 2. `base_url` support
- `AnthropicClient`: accepts `base_url` and maps it to `anthropic_api_url`.
- `GoogleClient`: accepts `base_url` but Google doesn't support it (correct).

### 3. Update validators.py with models from CLI
- Sync `VALID_MODELS` dict with CLI model options after Feature 1 is complete
