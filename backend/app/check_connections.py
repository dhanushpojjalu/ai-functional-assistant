import argparse

import httpx
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.config import Settings
from app.database import create_database_engine
from app.services.ollama import OllamaClient, OllamaError
from app.services.supabase_auth import SupabaseAuthClient, SupabaseAuthError


def check_database(settings: Settings) -> str:
    engine = create_database_engine(settings)
    try:
        with engine.connect() as connection:
            version = connection.execute(
                text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
            ).scalar_one_or_none()
    except SQLAlchemyError:
        raise RuntimeError("Could not query PostgreSQL. Check DATABASE_URL and network access.") from None
    finally:
        engine.dispose()

    if version is None:
        return "PostgreSQL reachable. pgvector is missing. Run the Alembic migration."
    return f"PostgreSQL reachable, pgvector {version}."


def check_ollama(settings: Settings, http: httpx.Client, run_inference: bool) -> str:
    ollama = OllamaClient(settings, http)
    models = ollama.list_models()
    for model in (settings.ollama_llm_model, settings.ollama_embed_model):
        tag = model if ":" in model.rsplit("/", 1)[-1] else f"{model}:latest"
        if tag not in models:
            raise OllamaError("A configured model is missing. Check the model names and run ollama pull.")
    if run_inference:
        ollama.generate("Reply with only the word OK.")
        ollama.embed(["Phase 1 connectivity check"])
        return f"Ollama reachable. Generation and {settings.ollama_embed_dimensions}-dimension embeddings passed."
    return "Ollama reachable. Both configured models are installed."


def main() -> int:
    parser = argparse.ArgumentParser(description="Check Phase 1 service connectivity.")
    parser.add_argument("services", nargs="+", choices=("ollama", "database", "auth"))
    parser.add_argument("--inference", action="store_true", help="Run Ollama generation and embedding checks.")
    args = parser.parse_args()
    try:
        settings = Settings()
    except ValueError:
        print("Invalid settings. Review the root .env file.")
        return 1

    failed = False
    with httpx.Client(trust_env=False) as http:
        for service in args.services:
            try:
                if service == "ollama":
                    print(check_ollama(settings, http, args.inference))
                elif service == "database":
                    print(check_database(settings))
                else:
                    SupabaseAuthClient(settings, http).check_connection()
                    print("Supabase Auth reachable.")
            except (ValueError, RuntimeError) as error:
                print(f"{service}: {error}")
                failed = True
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
