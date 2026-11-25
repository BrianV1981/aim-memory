# A.I.M. Memory (RAG 5.21)


<div align="center">
  <p><em>The mathematically verified, 95.6% Recall standalone memory engine for AI Agents.</em></p>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-green.svg" alt="License"></a>
  <img src="https://img.shields.io/badge/Version-v1.0.1-00d4ff.svg" alt="Version">
  <img src="https://img.shields.io/badge/Python-3.10+-blue.svg" alt="Python Version">
  <img src="https://img.shields.io/badge/LongMemEval-95.6%25_Recall-orange.svg" alt="LongMemEval">
</div>


<div align="center">
  <a href="https://www.buymeacoffee.com/BrianV1981" target="_blank"><img src="https://cdn.buymeacoffee.com/buttons/v2/default-yellow.png" alt="Buy Me A Coffee" style="height: 60px !important;width: 217px !important;" ></a>
</div>

---

**A.I.M. Memory** is a highly portable, zero-setup Retrieval-Augmented Generation (RAG) module extracted from the core A.I.M. Engineering Exoskeleton. 

It is specifically engineered to solve the "Amnesia Problem" and "Entity Blindness" that plague standard vector databases during long-running agentic sessions. It achieves this by fusing dense semantic vectors with strict lexical inclusion algorithms.

## 🏆 Benchmark Performance

On the rigorous academic **LongMemEval** "Needle in a Haystack" benchmark (19,195 complex, multi-session conversation histories, ICLR 2025), commercial enterprise systems typically score between 82% and 94% on end-to-end recall.

Because A.I.M. Memory mathematically cures Entity Blindness, it matches or exceeds current retrieval SOTA on the public LongMemEval leaderboard using only a free, local embedding model. It achieves a verified **95.6% Recall@5** score, and a staggering **88.2% Recall@1** score (meaning 88% of the time, the exact target is the very first document returned out of 100,000+ chunks).

*(Note: Reproduction scripts and documentation are tracked in `benchmarks/geminicli/longmemeval_scripts/`. The 881 MB raw `.jsonl` retrieval output logs and 500 MB+ compiled `.lance` databases are excluded via `.gitignore` and can be regenerated locally with those scripts).*

> **⚠️ Transparency Disclaimer (Retrieval vs. E2E):** 
> Please note that the 95.6% score represents absolute **Retrieval Accuracy** (the mathematical ability of the database to pull the exact target document). Systems like OMEGA (95.4%) are graded on **End-to-End (E2E) QA Accuracy** (retrieving the document *and* generating a passing answer via an LLM like GPT-4). 
> 
> While our internal testing shows near-perfect E2E generation when the correct context is retrieved, executing a fully automated, agentic 500-question E2E benchmark on local hardware is an ongoing logistical challenge for a solo open-source developer. This module provides the state-of-the-art retrieval engine; you supply the reasoning model!

## 🧠 The Architecture (RAG 5.21)
This module does not rely on brute-forcing massive context windows or burning expensive cloud API tokens. It uses a surgical, two-pillar architecture:

1. **Embedded LanceDB (The Foundation):** Operates on an embedded, serverless columnar vector database. It strictly requires speaker-boundary chunking (500–1,500 chars) to prevent semantic dilution.
2. **Entity Intersection Reranker (The Secret Sauce):** Standard vector models treat names like "Jack camping" and "Jessica camping" as mathematically identical. A.I.M. cures this. It executes Reciprocal Rank Fusion (RRF) between Ollama semantic search and Tantivy Full-Text Search (FTS). It then explicitly checks the raw text for the Proper Nouns requested by the user. If an exact entity match is found, it aggressively multiplies the fragment's score by **1.5x**, mathematically forcing exact entity hits to the absolute top of the results.

---

## 📂 Repository Structure

```text
aim-memory/
├── aim_memory/                  # The standalone, pip-installable module
│   ├── __init__.py              # Unified API (MemoryClient)
│   ├── cli.py                   # Standalone command-line interface
│   ├── embeddings.py            # Local Ollama embedding logic
│   ├── engine.py                # LanceDB connection and PyArrow schemas
│   └── retrieval.py             # Tantivy FTS and 1.5x Entity Reranker logic
│
├── benchmarks/                  # Execution scripts and immutable proof logs
│   ├── databases/               # (Git ignored) Storage for massive .lance files
│   ├── geminicli/               # Evaluators built for the Google Gemini CLI
│   │   ├── locomo-v2/           # Scripts for interactive agent evaluation
│   │   └── longmemeval_scripts/ # The pipeline that achieved the 95.6% score
│   └── opencode/                # Evaluators built for DeepSeek/Claude forks
│       └── locomo-v2/           # OpenCode TUI-specific orchestration
│
├── example.py                   # Quickstart test script
├── requirements.txt             # 5 core dependencies (lancedb, tantivy, etc.)
└── setup.py                     # Package installation configuration
```

*(Note: For deep-dive explanations of the specific execution scripts, please navigate into the respective subdirectories and read their local README files).*

---

## 🗺️ Roadmap & Next Steps
While the core RAG 5.21 retrieval engine is complete, ongoing enhancements include:
*   **Agentic Query Rewriting:** Implementing an LLM pre-step to perform calendar math on temporal questions (e.g., converting "two weeks ago" into explicit timestamps).
*   **FlashRank Cross-Encoding:** Integrating local `ms-marco-MiniLM-L-6-v2` re-ranking as an optional third pass for extreme edge cases.
*   **LongMemEval-V2 Support:** Preparing the architecture for the next iteration of the benchmark.

---

## 🚀 Installation & Setup

Because this module is standalone, it requires zero cloud configuration. Everything runs locally on your own hardware.

### Prerequisites
1. **Python 3.10+**
2. **Ollama:** You must have [Ollama](https://ollama.com/) installed and running locally.
3. Pull the required embedding model:
   ```bash
   ollama pull nomic-embed-text
   ```

### Quick Install
```bash
git clone https://github.com/BrianV1981/aim-memory.git
cd aim-memory
pip install -r requirements.txt
pip install -e .
# Optional cloud/rerank extras: pip install -e ".[cloud,rerank,dev]"
```

### Run Offline Tests
```bash
pytest tests/ -v
```

---

## 💻 Usage: The Unified Python API

Integration into an external Python script, Agent framework, or evaluation runner requires only three lines of code.

```python
from aim_memory import MemoryClient

# 1. Initialize the Client (Database is created automatically if missing)
mem = MemoryClient(db_path="./my_project/memory_lance")

# 2. Ingest Data (Native chunking and vector embedding via Ollama)
mem.ingest_text(
    text="The user prefers strict TDD and Python 3.12 for all backend services.",
    session_id="session_001",
    metadata={"source": "user_preferences"}
)

# 3. Execute Hybrid Search (Vector + Tantivy FTS + Proper Noun Multiplier)
results = mem.search(
    query="What testing framework does the user prefer?",
    top_k=5
)

for res in results:
    print(f"[{res.get('score'):.4f}] {res.get('content')}")
```

---

## 🖥️ Usage: The Standalone CLI

If you are building Bash scripts or using an agent that prefers CLI tooling, `aim-memory` comes with a native command-line interface.

### Execute a Search
```bash
python3 aim_memory/cli.py search "How does the caching system work?"
```

**Options:**
* `--db`: Point to a specific LanceDB directory (default: `./memory_lance`)
* `--top_k`: Number of results to retrieve (default: `10`)


---

## 🔬 Reproducing the Benchmarks

This repository contains the Python execution scripts and runner docs used to evaluate the A.I.M. architecture on academic datasets (`881 MB` `.jsonl` retrieval logs and `500 MB+` compiled `.lance` databases are excluded via `.gitignore`).

All benchmarking logic is organized inside the `benchmarks/` directory, separated by the specific agentic framework being tested:

*   **`benchmarks/geminicli/`**: Contains the execution scripts designed for the official Gemini CLI. (Includes the `longmemeval_scripts` used to achieve the 95.6% score).
*   **`benchmarks/opencode/`**: Contains execution scripts adapted for the `aim-opencode` fork (DeepSeek/Claude).

*(Note: The actual 500MB+ compiled LanceDB vector databases are excluded from this repository via `.gitignore` to maintain a lightweight package size. You can rebuild them locally using the provided `build_memeval_lance.py` scripts, but **be warned this can take upwards of 12 hours** depending on your local GPU, as it requires generating 100,000+ embeddings via Ollama).*


---

## 🤖 The Parent Project: A.I.M. OS

**`aim-memory` is a modular, standalone replica extracted from the A.I.M. Engineering Exoskeleton ([J.O.S.H.U.A. (`aim-joshua`)](https://github.com/BrianV1981/aim-joshua), successor to [aim](https://github.com/BrianV1981/aim)).**

A.I.M. is an open-source engineering exoskeleton designed to solve context amnesia and drift in long-running autonomous AI coding sessions. While I have massive plans for the broader A.I.M. ecosystem (including GitOps bridges and cognitive routing), my absolute primary focus lately has been perfecting **memory retrieval**. 

I realized that if an agent can't mathematically remember a fact from 40 sessions ago, it can't function autonomously. That obsession led to the creation of the RAG 5.21 architecture you see in this repository. 

I am incredibly proud of achieving the 95.6% score on LongMemEval, but I know the finish line is always moving. I am actively looking forward to LongMemEval-V2 and the brutal new challenges it will pose to vector retrieval engines!

---

## ⚖️ License

Released under the [MIT License](LICENSE).

<!-- AIM_ECOSYSTEM_START -->
### 🧬 The A.I.M. Ecosystem

Modular A.I.M. (*Actual Intelligent Memory*) repositories — see **[aim-ecosystem](https://github.com/BrianV1981/aim-ecosystem)** for the complete versioned registry.

- **[aim-connect](https://github.com/BrianV1981/aim-connect)** — Self-hosted browser cockpit & mobile web IDE.
- **[aim-joshua](https://github.com/BrianV1981/aim-joshua)** — Cross-CLI agentic exoskeleton (`v1.1.4`: `HANDOFF.md`, `memory-wiki/`, LanceDB MCP, `git worktree` GitOps, encrypted Blackbox).
- **[aim-memory](https://github.com/BrianV1981/aim-memory)** — Standalone RAG 5.21 LanceDB + Tantivy + Entity Reranker library (`v1.0.1`).
- **[aim-mailbox](https://github.com/BrianV1981/aim-mailbox)** — Pure-stdlib Maildir inter-agent post office & wake router (`v0.2.0`).
- **[aim-skill-library](https://github.com/BrianV1981/aim-skill-library)** & **[aim-coagents](https://github.com/BrianV1981/aim-coagents)** — Cross-harness skills and specialist personas/blueprints.
<!-- AIM_ECOSYSTEM_END -->

