import httpx

from app.config import Settings


class OllamaError(RuntimeError):
    pass


def _read_telemetry(payload, telemetry):
    if telemetry is None:
        return
    for key in ("load_duration", "prompt_eval_duration", "eval_duration", "total_duration"):
        value = payload.get(key)
        if type(value) is int and value >= 0:
            telemetry[key] = value / 1_000_000_000
    for key in ("prompt_eval_count", "eval_count"):
        value = payload.get(key)
        if type(value) is int and value >= 0:
            telemetry[key] = value


class OllamaClient:
    def __init__(self, settings: Settings, http: httpx.Client):
        self.settings = settings
        self.http = http

    def _request(self, method: str, path: str, *, timeout_seconds=None, **kwargs) -> dict:
        timeout = self.settings.ollama_timeout_seconds if timeout_seconds is None else timeout_seconds
        try:
            response = self.http.request(
                method,
                f"{self.settings.ollama_base_url.rstrip('/')}{path}",
                timeout=httpx.Timeout(timeout, connect=min(5, timeout)),
                follow_redirects=False,
                **kwargs,
            )
            response.raise_for_status()
            payload = response.json()
        except httpx.TimeoutException:
            raise OllamaError("Ollama request timed out.") from None
        except httpx.HTTPStatusError as error:
            raise OllamaError(f"Ollama returned HTTP {error.response.status_code}.") from None
        except (httpx.RequestError, httpx.InvalidURL):
            raise OllamaError("Could not connect to Ollama.") from None
        except ValueError:
            raise OllamaError("Ollama returned invalid JSON.") from None
        if not isinstance(payload, dict) or "error" in payload:
            raise OllamaError("Ollama returned an invalid response.")
        return payload

    def list_models(self) -> set[str]:
        models = self._request("GET", "/api/tags").get("models")
        if not isinstance(models, list) or not all(
            isinstance(model, dict) and isinstance(model.get("name"), str) for model in models
        ):
            raise OllamaError("Ollama returned an invalid model list.")
        return {model["name"] for model in models}

    def generate(self, prompt: str) -> str:
        return self._generate(prompt)[0]

    def generate_structured(self, prompt: str, schema: dict, *, system: str, max_tokens: int, keep_alive=0,
                            context=None, timeout_seconds=None, temperature=0, include_usage=False, telemetry=None):
        return self._generate(
            prompt,
            response_format=schema,
            options={"num_predict": max_tokens, "temperature": temperature,
                     "num_ctx": self.settings.ollama_num_ctx if context is None else context},
            keep_alive=keep_alive,
            system=system,
            timeout_seconds=timeout_seconds,
            include_usage=include_usage,
            telemetry=telemetry,
        )

    def _generate(self, prompt, *, response_format=None, options=None, keep_alive=None, system=None,
                  timeout_seconds=None, include_usage=False, telemetry=None):
        request = {
            "model": self.settings.ollama_llm_model,
            "prompt": prompt,
            "stream": False,
            "options": {"num_ctx": self.settings.ollama_num_ctx, **(options or {})},
            "keep_alive": self.settings.ollama_keep_alive if keep_alive is None else keep_alive,
        }
        if system is not None:
            request["system"] = system
        if response_format is not None:
            request["format"] = response_format
        payload = self._request("POST", "/api/generate", timeout_seconds=timeout_seconds, json=request)
        result = payload.get("response")
        if payload.get("done") is not True or not isinstance(result, str) or not result.strip():
            raise OllamaError("Ollama returned an incomplete or empty response.")
        _read_telemetry(payload, telemetry)
        duration = payload.get("load_duration")
        load_seconds = duration / 1_000_000_000 if type(duration) is int and duration >= 0 else None
        if include_usage:
            tokens = payload.get("prompt_eval_count")
            return result, load_seconds, tokens if type(tokens) is int and tokens >= 0 else None
        return result, load_seconds

    def embed(self, inputs: list[str], *, keep_alive=None, timeout_seconds=None, telemetry=None) -> list[list[float]]:
        payload = self._request(
            "POST",
            "/api/embed",
            timeout_seconds=timeout_seconds,
            json={
                "model": self.settings.ollama_embed_model,
                "input": inputs,
                "truncate": False,
                "options": {"num_ctx": self.settings.ollama_num_ctx},
                "keep_alive": self.settings.ollama_keep_alive if keep_alive is None else keep_alive,
            },
        )
        vectors = payload.get("embeddings")
        if not isinstance(vectors, list) or len(vectors) != len(inputs) or not all(
            isinstance(vector, list)
            and len(vector) == self.settings.ollama_embed_dimensions
            and all(type(value) in (float, int) and -3.4e38 < value < 3.4e38 for value in vector)
            for vector in vectors
        ):
            raise OllamaError("Ollama returned invalid embeddings.")
        _read_telemetry(payload, telemetry)
        return vectors
