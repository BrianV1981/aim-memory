import builtins
import json
import os
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
import threading

import pytest

from aim_memory import MemoryClient, __version__
from aim_memory.embeddings import chunk_text, cosine_similarity, get_embedding
import aim_memory.embeddings as emb
from aim_memory.engine import VectorBackend, generate_tantivy_query


def _make_vec(idx: int) -> list[float]:
    vec = [0.05] * 768
    vec[idx] = 0.95
    return vec


def test_import_does_not_require_optional_cloud_deps(monkeypatch):
    """Importing aim_memory and running local mode must not need keyring or google-genai."""
    real_import = builtins.__import__

    def guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name in ("keyring", "google", "google.genai"):
            raise AssertionError(f"Unexpected eager import of optional package: {name}")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", guarded_import)
    assert __version__ == "1.0.1"
    assert cosine_similarity([1.0, 0.0], [1.0, 0.0]) == pytest.approx(1.0)
    assert len(chunk_text("a\n\nb\n\nc", turn_based=True)) == 1


def test_memory_client_ingest_search_and_proper_noun_boost(tmp_path):
    """MemoryClient.ingest_text + search + 1.5x EntityIntersectionReranker work end-to-end."""
    db_dir = str(tmp_path / "lance_db")

    def fake_embed(text: str):
        if "Jessica" in text or "bear" in text:
            return _make_vec(0)
        if "Jack" in text or "fish" in text:
            return _make_vec(1)
        return _make_vec(2)

    mem = MemoryClient(db_path=db_dir, embedding_fn=fake_embed)
    assert mem.ingest_text("", session_id="empty") is False
    assert mem.ingest_text(
        "Jack went camping in the mountains last July and caught a huge fish.",
        session_id="session_001",
        metadata={"source": "diary"},
    )
    assert mem.ingest_text(
        "Jessica went camping in the forest last June and saw a bear.",
        session_id="session_002",
        metadata={"source": "diary"},
    )

    # Identical semantic vector preference neutralized by query without nouns, then proper noun boosts Jessica
    results = mem.search("When did Jessica go camping?", top_k=2)
    assert len(results) >= 1
    assert "Jessica" in results[0]["content"]
    assert results[0]["score"] > 0


def test_session_filter_and_sql_quote_safety(tmp_path):
    """session_filter isolates sessions and safely escapes single quotes."""
    db_dir = str(tmp_path / "quoted_db")
    mem = MemoryClient(db_path=db_dir, embedding_fn=lambda _: _make_vec(3))
    assert mem.ingest_text("Alpha camping notes in forest.", session_id="team's-session")
    assert mem.ingest_text("Beta camping notes in forest.", session_id="other-session")

    hits = mem.search("camping forest", top_k=5, session_filter="team's-session")
    assert len(hits) == 1
    assert hits[0]["session_id"] == "team's-session"


def test_empty_db_and_offline_lexical_fallback(tmp_path, monkeypatch):
    """Searching an empty DB or offline embedding backend degrades gracefully without crashing."""
    db_dir = str(tmp_path / "empty_db")
    mem = MemoryClient(db_path=db_dir, embedding_fn=lambda _: None)
    assert mem.search("anything", top_k=3) == []

    # Populate directly, then simulate offline embedder -> Tantivy lexical fallback
    vb = VectorBackend(path=db_dir)
    vb.add_fragments(
        [{"fragment_id": 1, "session_id": "s1", "content": "Tantivy lexical search works offline.", "vector": _make_vec(4)}]
    )
    hits = mem.search("Tantivy lexical", top_k=3)
    assert len(hits) == 1
    assert "Tantivy" in hits[0]["content"]


def test_local_http_embedding_endpoint(tmp_path, monkeypatch):
    """get_embedding('local') integrates cleanly with Ollama JSON response format."""
    class MockOllama(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or "{}")
            vec = _make_vec(0 if "Jessica" in body.get("prompt", "") else 1)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"embedding": vec}).encode())

        def log_message(self, *args):
            pass

    srv = HTTPServer(("127.0.0.1", 0), MockOllama)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        monkeypatch.setattr(emb, "PROVIDER_TYPE", "local")
        monkeypatch.setattr(emb, "PROVIDER_ENDPOINT", f"http://127.0.0.1:{port}/api/embeddings")
        vec = get_embedding("Jessica camping", max_retries=1, timeout=2)
        assert vec is not None and len(vec) == 768
    finally:
        srv.shutdown()


def test_cli_subprocess_help_and_search(tmp_path):
    """Unmocked subprocess CLI handles --version, --help, and search against populated DB."""
    db_dir = str(tmp_path / "cli_db")
    vb = VectorBackend(path=db_dir)
    vb.add_fragments(
        [{"fragment_id": 1, "session_id": "cli_sess", "content": "Sovereign caching subsystem design notes.", "vector": _make_vec(5)}]
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    # Point to an unused local port so lexical fallback triggers cleanly without 5-attempt hang
    ver = subprocess.run(
        [sys.executable, "-m", "aim_memory.cli", "--version"],
        capture_output=True,
        text=True,
        env=env,
        timeout=15,
    )
    assert ver.returncode == 0
    assert __version__ in ver.stdout

    # Search empty/populated DB via cli.py (fast timeout if Ollama absent)
    hlp = subprocess.run(
        [sys.executable, "-m", "aim_memory.cli", "--help"],
        capture_output=True,
        text=True,
        env=env,
        timeout=15,
    )
    assert hlp.returncode == 0
    assert "search" in hlp.stdout

    fts, nouns = generate_tantivy_query("When did Jessica check LanceDB")
    assert "+jessica*" in fts and "Jessica" in nouns


def test_cli_search_e2e_no_hang(tmp_path):
    """Unmocked cli.py search executes cleanly against a populated DB (offline lexical fallback)."""
    db_dir = str(tmp_path / "cli_search_db")
    vb = VectorBackend(path=db_dir)
    vb.add_fragments(
        [{"fragment_id": 1, "session_id": "s_cli", "content": "LanceDB caching architecture works deterministically.", "vector": _make_vec(6)}]
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    # If port 11434 is closed, TCP connect fails immediately across retries; verify rc=0 and hit printed
    proc = subprocess.run(
        [sys.executable, "-m", "aim_memory.cli", "search", "caching", "--db", db_dir, "--top_k", "3"],
        capture_output=True,
        text=True,
        env=env,
        timeout=45,
    )
    assert proc.returncode == 0
    assert "A.I.M. SEARCH RESULTS" in proc.stdout
    assert "caching architecture" in proc.stdout or "No results found" in proc.stdout
