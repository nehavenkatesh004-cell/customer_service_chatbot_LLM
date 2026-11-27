import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from supportbot.clock import FakeClock  # noqa: E402
from supportbot.config import Settings  # noqa: E402
from supportbot.rag.documents import load_knowledge_base  # noqa: E402

KB = ROOT / "data" / "knowledge_base"
FAQ = ROOT / "dataset" / "dataset.csv"


@pytest.fixture
def settings():
    s = Settings()      # fresh copy per test, so runtime changes never leak
    s.set("rag.use_llm", "off")   # tests are deterministic even if GOOGLE_API_KEY is set
    return s


@pytest.fixture
def clock():
    # Monday 16 Nov 2026, 10:00 IST
    return FakeClock("2026-11-16T10:00:00")


@pytest.fixture
def docs():
    return load_knowledge_base(KB, FAQ)     # policy documents + the training project's FAQ dataset


@pytest.fixture
def kb_dirs(tmp_path):
    incoming = tmp_path / "incoming"
    incoming.mkdir()
    return incoming, tmp_path / "store"


def doc_text(doc_id, version, body, effective="2026-03-01", expiry="", access="public", product="all",
             region="GLOBAL", topic=None, title=None):
    return f"""---
doc_id: {doc_id}
title: {title or doc_id.replace('-', ' ').title()}
version: {version}
doc_type: policy
topic: {topic or doc_id}
product: {product}
region: {region}
access_level: {access}
effective_date: {effective}
expiry_date: {expiry}
---
{body}
"""


def copy_kb(name: str, dest: Path, new_name: str | None = None):
    shutil.copy(KB / name, dest / (new_name or name))
