"""Filesystem and runtime configuration."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv


ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
STATIC_DIR = ROOT / "static"
DEFAULT_DB_PATH = DATA_DIR / "answertriage.sqlite3"
DEFAULT_RUN_PATH = DATA_DIR / "runs" / "pilot_uqlm_qwen25.json"
DEFAULT_DATASET_PATH = DATA_DIR / "datasets" / "qinghe_handbook_miniqa.jsonl"

load_dotenv(ROOT / ".env")


def get_db_path() -> Path:
    return Path(os.getenv("ANSWER_TRIAGE_DB", str(DEFAULT_DB_PATH))).expanduser().resolve()


def get_run_path() -> Path:
    return Path(os.getenv("ANSWER_TRIAGE_RUN", str(DEFAULT_RUN_PATH))).expanduser().resolve()


def get_dataset_path() -> Path:
    return Path(os.getenv("ANSWER_TRIAGE_DATASET", str(DEFAULT_DATASET_PATH))).expanduser().resolve()


def get_ollama_base_url() -> str:
    return os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")


def get_ollama_model() -> str:
    return os.getenv("OLLAMA_MODEL", "qwen2.5:1.5b")


def get_nli_model() -> str:
    """HF model id or local directory containing DeBERTa-large-MNLI weights."""

    return os.getenv("UQLM_NLI_MODEL", "microsoft/deberta-large-mnli")
