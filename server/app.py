"""
MapleClear Local Inference Server

FastAPI server that provides local AI inference for simplifying and translating
Canadian government text. Supports multiple backends (llama.cpp, vLLM) and
maintains a local terminology cache.
"""

import os
import re
from contextlib import asynccontextmanager, closing
from pathlib import Path
from typing import List
import sqlite3

try:
    from dotenv import load_dotenv  # type: ignore
    load_dotenv()
except ImportError:
    pass  # python-dotenv not available, use system environment

import uvicorn  # type: ignore # pylint: disable=import-error
from fastapi import (Depends,  # type: ignore # pylint: disable=import-error
                     FastAPI, HTTPException)
from fastapi.middleware.cors import CORSMiddleware # type: ignore # pylint: disable=import-error
from fastapi.staticfiles import StaticFiles # type: ignore # pylint: disable=import-error
from pydantic import (BaseModel,  # type: ignore # pylint: disable=import-error
                      Field)

from .backends.base import InferenceBackend
from .backends.llama_cpp import LlamaCppBackend
from .backends.vllm_backend import VLLMBackend
from .backends.huggingface_backend import HuggingFaceBackend
from .backends.lmstudio_backend import LMStudioBackend
from .backends.groq_backend import GroqBackend
from .prompts.schema import (AcronymResponse, ModelInfo,
                             SimplificationResponse, TranslationResponse)


def normalize_language_input(language_input: str) -> str:
    """
    Convert language codes to full language names for clarity.
    Accepts both codes (fr, iu) and full names (French, Inuktitut).
    Returns the full language name.
    """
    language_mapping = {
        "fr": "French",
        "french": "French",
        "iu": "Inuktitut",
        "inuktitut": "Inuktitut",
        "en": "English",
        "english": "English",
        "es": "Spanish",
        "spanish": "Spanish",
        "de": "German",
        "german": "German",
        "zh": "Chinese",
        "chinese": "Chinese",
        "pa": "Punjabi",
        "punjabi": "Punjabi",
        "ar": "Arabic",
        "arabic": "Arabic",
        "tl": "Tagalog",
        "tagalog": "Tagalog",
        "it": "Italian",
        "italian": "Italian"
    }

    lookup_key = language_input.lower().strip()
    return language_mapping.get(lookup_key, language_input.title())

class Config:
    """Configuration for the MapleClear server."""
    MODEL_PATH = os.getenv("MAPLECLEAR_MODEL_PATH",
                           "openai/gpt-oss-20b")  # Use the 20B gpt-oss model for hackathon
    # Default to Groq backend for testing
    BACKEND = os.getenv("MAPLECLEAR_BACKEND", "groq")
    ADAPTERS = os.getenv("MAPLECLEAR_ADAPTERS", "").split(
        ",") if os.getenv("MAPLECLEAR_ADAPTERS") else []
    TERMS_DB = os.getenv("MAPLECLEAR_TERMS_DB", "data/terms.sqlite")
    HOST = os.getenv("MAPLECLEAR_HOST", "127.0.0.1")
    PORT = int(os.getenv("MAPLECLEAR_PORT", "11434"))


# Upper bound on text accepted per request. The extension sends one section
# at a time; anything larger is almost certainly a whole page (or abuse) and
# would blow past the model's context window / a paid API budget.
MAX_TEXT_CHARS = 20_000
MAX_CONTEXT_CHARS = 2_000


class SimplifyRequest(BaseModel):
    """Request/Response Models"""
    text: str = Field(..., min_length=1, max_length=MAX_TEXT_CHARS,
                      description="Text to simplify")
    target_grade: int = Field(
        7, ge=1, le=12, description="Target reading grade level (6-8)")
    preserve_acronyms: bool = Field(
        True, description="Preserve known acronyms")
    context: str = Field(
        "", max_length=MAX_CONTEXT_CHARS,
        description="Additional context about the document")


class TranslateRequest(BaseModel):
    """Request model for translation."""
    text: str = Field(..., min_length=1, max_length=MAX_TEXT_CHARS,
                      description="Text to translate")
    target_language: str = Field(
        "French", max_length=64,
        description="Target language name (French, Inuktitut, etc.)")
    preserve_terms: bool = Field(
        True, description="Preserve official terminology")
    experimental: bool = Field(
        False, description="Enable experimental features")


class AcronymRequest(BaseModel):
    """Request model for acronym expansion."""
    text: str = Field(..., min_length=1, max_length=MAX_TEXT_CHARS,
                      description="Text containing potential acronyms")
    context: str = Field("", max_length=MAX_CONTEXT_CHARS,
                         description="Context to help with disambiguation")


# Backends that send page text to a third-party API (see backends/).
CLOUD_BACKENDS = {"groq"}


class HealthResponse(BaseModel):
    """Response model for health check."""
    status: str
    model_info: ModelInfo
    local_mode: bool  # False when page text is sent to a third-party API
    demo_mode: bool = False  # canned responses; nothing is sent anywhere
    backend: str
    adapters: List[str]


@asynccontextmanager
async def lifespan(fastapi_app: FastAPI):
    """Manage startup and shutdown events for the FastAPI app."""
    print("🍁 Starting MapleClear server...")
    print(f"Backend: {Config.BACKEND}")
    print(f"Model path: {Config.MODEL_PATH}")
    print(f"Adapters: {Config.ADAPTERS}")

    try:
        if Config.BACKEND == "llama.cpp":
            fastapi_app.state.backend = LlamaCppBackend(
                model_path=Config.MODEL_PATH,
                adapters=Config.ADAPTERS
            )
        elif Config.BACKEND == "vllm":
            fastapi_app.state.backend = VLLMBackend(
                model_path=Config.MODEL_PATH,
                adapters=Config.ADAPTERS
            )
        elif Config.BACKEND == "huggingface":
            fastapi_app.state.backend = HuggingFaceBackend(
                model_path=Config.MODEL_PATH,
                adapters=Config.ADAPTERS
            )
        elif Config.BACKEND == "lmstudio":
            fastapi_app.state.backend = LMStudioBackend(
                model_path=Config.MODEL_PATH,
                adapters=Config.ADAPTERS
            )
        elif Config.BACKEND == "groq":
            fastapi_app.state.backend = GroqBackend(
                model_path=Config.MODEL_PATH,
                adapters=Config.ADAPTERS
            )
        else:
            raise ValueError(f"Unknown backend: {Config.BACKEND}")

        await fastapi_app.state.backend.initialize()
        print(
            f"✅ MapleClear server ready on http://{Config.HOST}:{Config.PORT}")

    except Exception as e:
        print(f"❌ Failed to initialize backend: {e}")
        raise

    try:
        yield
    finally:
        # Shutdown logic
        if hasattr(fastapi_app.state, 'backend') and fastapi_app.state.backend:
            await fastapi_app.state.backend.cleanup()

app = FastAPI(
    title="MapleClear Inference Server",
    description="Local AI inference for simplifying Canadian government text",
    version="0.1.0",
    lifespan=lifespan
)

# Cross-origin access is limited to browser-extension origins (the extension
# routes all server calls through its background worker) plus localhost pages
# for dev/demo. Override with MAPLECLEAR_ALLOWED_ORIGIN_REGEX if needed.
ALLOWED_ORIGIN_REGEX = os.getenv(
    "MAPLECLEAR_ALLOWED_ORIGIN_REGEX",
    r"^(chrome-extension|moz-extension|safari-web-extension)://[a-z0-9-]+$"
    r"|^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
)

app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=ALLOWED_ORIGIN_REGEX,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


def get_backend() -> InferenceBackend:
    """Dependency to get the current backend instance."""
    return app.state.backend


@app.get("/health", response_model=HealthResponse)
async def health_check(backend: InferenceBackend = Depends(get_backend)):
    """Health check endpoint with model information."""
    model_info = await backend.get_model_info()
    demo_mode = bool(getattr(backend, "demo_mode", False))
    return HealthResponse(
        status="healthy",
        model_info=model_info,
        local_mode=demo_mode or Config.BACKEND not in CLOUD_BACKENDS,
        demo_mode=demo_mode,
        backend=Config.BACKEND,
        adapters=Config.ADAPTERS
    )


@app.post("/simplify", response_model=SimplificationResponse)
async def simplify_text(
    request: SimplifyRequest,
    backend: InferenceBackend = Depends(get_backend)
):
    """Simplify text to plain language."""
    try:
        response = await backend.simplify(
            text=request.text,
            target_grade=request.target_grade,
            preserve_acronyms=request.preserve_acronyms,
            context=request.context
        )
        return response
    except Exception as e:
        print(f"Simplification failed: {e}")
        raise HTTPException(
            status_code=502, detail="Simplification failed") from e


@app.post("/translate", response_model=TranslationResponse)
async def translate_text(
    request: TranslateRequest,
    backend: InferenceBackend = Depends(get_backend)
):
    """Translate text to target language."""
    try:
        # Normalize language input to full name
        normalized_language = normalize_language_input(request.target_language)

        response = await backend.translate(
            text=request.text,
            target_language=normalized_language,
            preserve_terms=request.preserve_terms,
            experimental=request.experimental
        )
        return response
    except Exception as e:
        print(f"Translation failed: {e}")
        raise HTTPException(
            status_code=502, detail="Translation failed") from e


@app.post("/expand-acronyms", response_model=AcronymResponse)
def expand_acronyms(request: AcronymRequest):
    """Find and expand acronyms in text.

    A plain ``def`` endpoint: FastAPI runs it in its threadpool, so the
    blocking sqlite3 calls don't stall the event loop that serves the
    (much slower) simplify/translate requests.
    """
    try:
        # Simple regex to find potential acronyms
        potential_acronyms = re.findall(r'\b[A-Z]{2,}\b', request.text)

        found_acronyms = []

        # Try to connect to database
        try:
            db_path = Path(Config.TERMS_DB).resolve()
            # Read-only: a missing database is reported instead of being
            # created empty (which would then hide the "run seed-terms" fix).
            # closing() because sqlite3's own context manager only commits.
            with closing(sqlite3.connect(f"{db_path.as_uri()}?mode=ro", uri=True)) as conn:
                cursor = conn.cursor()

                for acronym in set(potential_acronyms):
                    cursor.execute(
                        "SELECT expansion, definition, source_url FROM acronyms WHERE acronym = ?",
                        (acronym,)
                    )
                    row = cursor.fetchone()
                    if row:
                        found_acronyms.append({
                            "acronym": acronym,
                            "expansion": row[0],
                            "definition": row[1],
                            "source_url": row[2],
                            "confidence": 1.0,
                            "source": "local_cache"
                        })
        except (sqlite3.Error, OSError) as db_error:
            print(f"Database error: {db_error}")
            # If database fails, just return empty list

        return AcronymResponse(acronyms=found_acronyms)

    except Exception as e:
        print(f"Acronym expansion failed: {e}")
        raise HTTPException(
            status_code=500, detail="Acronym expansion failed") from e


if Path("demo").exists():
    app.mount("/demo", StaticFiles(directory="demo"), name="demo")


if __name__ == "__main__":
    uvicorn.run(
        "server.app:app",
        host=Config.HOST,
        port=Config.PORT,
        reload=True
    )
