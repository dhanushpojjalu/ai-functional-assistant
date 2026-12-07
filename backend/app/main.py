from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from app.dependencies import get_settings
from app.routes.access import router as access_router
from app.routes.chat import router as chat_router
from app.routes.health import router as health_router
from app.routes.impact import router as impact_router
from app.routes.documents import router as documents_router
from app.routes.indexing import router as indexing_router
from app.routes.projects import router as project_router
from app.services.access import AccessConflict, AccessDenied, ResourceNotFound
from app.services.chat_history import ChatInputError
from app.services.repository_providers import InvalidRepository

app = FastAPI(
    title="AI Functional Application Assistant",
    telemetry={"auto_configure": False, "tracing": False, "metrics": False, "logs": False},
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().allowed_app_origins,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
    max_age=600,
)
app.include_router(health_router, prefix="/api")
app.include_router(access_router, prefix="/api/v1")
app.include_router(project_router, prefix="/api/v1")
app.include_router(indexing_router, prefix="/api/v1")
app.include_router(chat_router, prefix="/api/v1")
app.include_router(impact_router, prefix="/api/v1")
app.include_router(documents_router, prefix="/api/v1")


@app.middleware("http")
async def prevent_private_api_caching(request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/api/v1/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(AccessDenied)
async def access_denied(_request, error):
    return JSONResponse(status_code=403, content={"detail": str(error)})


@app.exception_handler(ResourceNotFound)
async def resource_not_found(_request, error):
    return JSONResponse(status_code=404, content={"detail": str(error)})


@app.exception_handler(AccessConflict)
async def access_conflict(_request, error):
    return JSONResponse(status_code=409, content={"detail": str(error)})


@app.exception_handler(SQLAlchemyError)
async def database_error(_request, _error):
    return JSONResponse(status_code=503, content={"detail": "Database access is temporarily unavailable."})


@app.exception_handler(InvalidRepository)
async def invalid_repository(_request, error):
    return JSONResponse(status_code=422, content={"detail": str(error)})


@app.exception_handler(ChatInputError)
async def invalid_chat(_request, error):
    return JSONResponse(status_code=422, content={"detail": str(error)})


@app.exception_handler(RequestValidationError)
async def invalid_input(_request, error):
    # Validation responses may describe a field, but must not echo its submitted value.
    first = error.errors()[0]
    known_fields = {"name", "description", "provider", "url", "branch", "role", "user_id", "project_id",
                    "repository_id", "limit", "offset", "question", "repository_ids", "title"}
    field = next((item for item in first["loc"][1:] if isinstance(item, str) and item in known_fields), "")
    message = f"Check the {field} field." if field else "Check the submitted fields."
    return JSONResponse(status_code=422, content={"detail": message})
