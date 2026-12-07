"""Trusted local CLI for the Phase 2 repository proof of concept."""

import argparse
import json
from pathlib import Path
from time import perf_counter

import httpx
from sqlalchemy.exc import SQLAlchemyError

from app.config import Settings
from app.database import create_database_engine
from app.services.ollama import OllamaClient, OllamaError
from app.services.rag import RagPipeline

SAMPLE = Path(__file__).resolve().parents[1] / "samples" / "order_app"
QUESTIONS = (
    "How much discount does a gold customer receive?",
    "What happens if an order has no items?",
    "What does payment validation return if the payment currency differs from the order currency?",
    "What status follows when a paid order is shipped?",
    "Can a support agent cancel an order?",
    "Which carriers are used for international shipping?",
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--path", type=Path, default=SAMPLE, help="Local repository directory.")
    options = parser.add_mutually_exclusive_group(required=True)
    options.add_argument("--question", help="Ask one functional question.")
    options.add_argument("--samples", action="store_true", help="Run the built-in sample questions.")
    args = parser.parse_args()
    engine = None
    try:
        settings = Settings()
        engine = create_database_engine(settings)
        with httpx.Client(trust_env=False) as http:
            pipeline = RagPipeline(settings, engine, OllamaClient(settings, http))
            scope, metrics = pipeline.index(args.path)
            print(json.dumps({"index": metrics, "analysis_version": scope.version}), flush=True)
            started = perf_counter()
            for result in pipeline.answers(scope, QUESTIONS if args.samples else [args.question]):
                print(json.dumps(result, ensure_ascii=True), flush=True)
            print(json.dumps({"questions_wall_seconds": round(perf_counter() - started, 3)}), flush=True)
    except OllamaError as error:
        print(f"AI pipeline failed: {error}")
        return 1
    except (SQLAlchemyError, OSError, ValueError) as error:
        print(f"AI pipeline failed ({type(error).__name__}). Check the repository, settings and database migration.")
        return 1
    finally:
        if engine is not None:
            engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
