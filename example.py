import os
import tempfile

from aim_memory import MemoryClient


def main():
    print("🚀 Initializing A.I.M. Memory Engine (LanceDB + Ollama)...")
    with tempfile.TemporaryDirectory() as db_dir:
        mem = MemoryClient(db_path=os.path.join(db_dir, "example_memory_db"))

        print("\n📚 Ingesting sample data...")
        ok1 = mem.ingest_text(
            text="Jack went camping in the mountains last July and caught a huge fish.",
            session_id="session_001",
            metadata={"source": "user_diary"},
        )
        ok2 = mem.ingest_text(
            text="Jessica went camping in the forest last June and saw a bear.",
            session_id="session_002",
            metadata={"source": "user_diary"},
        )
        if ok1 and ok2:
            print("✅ Data ingested and natively embedded!")
        else:
            print("⚠️ Ollama unavailable — skipping embedding ingestion (lexical fallback ready).")

        print("\n🔍 Executing Hybrid Search (Query: 'Who went camping?')")
        results = mem.search(query="who went camping?", top_k=2)
        for i, res in enumerate(results):
            print(f"[Rank {i + 1}] Score: {res.get('score'):.4f} | {res.get('content')}")

        print("\n🔍 Executing RAG 5.21 Search (Query: 'When did Jessica go camping?')")
        results = mem.search(query="When did Jessica go camping?", top_k=2)
        for i, res in enumerate(results):
            print(f"[Rank {i + 1}] Score: {res.get('score'):.4f} | {res.get('content')}")

        print("\n🎉 Quickstart complete!")


if __name__ == "__main__":
    main()
