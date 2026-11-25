#!/usr/bin/env python3
import argparse
from datetime import datetime, timezone
import glob
import hashlib
import json
import math
import os
import sys
from typing import Callable, List, Optional

import lancedb
import pyarrow.dataset as ds

from .embeddings import get_embedding
from .engine import VectorBackend, _escape_sql_literal


def calculate_temporal_decay(score, timestamp_str, decay_rate=0.01):
    if not timestamp_str:
        return score
    try:
        ts_clean = timestamp_str.replace("Z", "+00:00")
        frag_time = datetime.fromisoformat(ts_clean)
        if frag_time.tzinfo is None:
            frag_time = frag_time.replace(tzinfo=timezone.utc)

        now = datetime.now(timezone.utc)
        age_days = max(0, (now - frag_time).days)
        decay_factor = math.exp(-decay_rate * age_days)
        return score * decay_factor
    except Exception:
        return score


def get_fragment_hash(res):
    content = res.get("content", "")
    f_type = res.get("type", "")
    session = res.get("session_id") or res.get("sessionId") or "Global"
    return hashlib.md5(f"{f_type}:{session}:{content[:500]}".encode()).hexdigest()


def get_aggregated_knowledge_map(db_path: str = "./memory_lance", root_dir: Optional[str] = None):
    k_map = {
        "foundation_knowledge": [],
        "expert_knowledge": [],
        "session_history": [],
    }
    base_dir = root_dir or os.getcwd()

    try:
        table = VectorBackend(path=db_path).get_table()
        df = table.search().limit(1000000).to_pandas()
        for t in ("foundation_knowledge", "expert_knowledge", "session_history"):
            sub_df = df[df["type"] == t]
            for sess_id, group in sub_df.groupby("session_id"):
                k_map[t].append(
                    {
                        "id": sess_id,
                        "filename": group.iloc[0].get("source_db", "live_session"),
                        "fragments": len(group),
                    }
                )
    except Exception:
        pass

    cartridges_dir = os.path.join(base_dir, "archive", "cartridges")
    if os.path.exists(cartridges_dir):
        for parquet_file in glob.glob(os.path.join(cartridges_dir, "*.parquet")):
            try:
                dataset = ds.dataset(parquet_file)
                df = dataset.to_table().to_pandas()
                for t in ("foundation_knowledge", "expert_knowledge", "session_history"):
                    if t not in df["type"].values:
                        continue
                    sub_df = df[df["type"] == t]
                    for sess_id, group in sub_df.groupby("session_id"):
                        k_map[t].append(
                            {
                                "id": sess_id,
                                "filename": os.path.basename(parquet_file),
                                "fragments": len(group),
                            }
                        )
            except Exception:
                pass

    return k_map


def print_knowledge_map(db_path: str = "./memory_lance"):
    k_map = get_aggregated_knowledge_map(db_path=db_path)
    print("\n--- A.I.M. KNOWLEDGE MAP (Index of Keys) ---")

    def print_category(title, items):
        if not items:
            return
        print(f"\n## {title}")
        for item in items:
            print(f"  - {item['filename']} [{item['fragments']} fragments] (ID: {item['id']})")

    print_category("FOUNDATION KNOWLEDGE (Mandates)", k_map["foundation_knowledge"])
    print_category("EXPERT KNOWLEDGE (Synapse)", k_map["expert_knowledge"])

    if k_map["session_history"]:
        print("\n## SESSION HISTORY")
        print(f"  - {len(k_map['session_history'])} historical sessions indexed.")


def expand_sandwich_context(results, db_path: str = "./memory_lance", root_dir: Optional[str] = None):
    expanded_results = []
    seen_ids = set()
    base_dir = root_dir or os.getcwd()

    try:
        table = VectorBackend(path=db_path).get_table()
    except Exception:
        table = None

    mem_db = lancedb.connect("memory://")

    def query_fragments(source_db, cond_str):
        if source_db and source_db.endswith(".parquet"):
            parquet_path = os.path.join(base_dir, "archive", "cartridges", source_db)
            if not os.path.exists(parquet_path):
                return []
            try:
                table_name = os.path.basename(parquet_path)
                if table_name not in mem_db.list_tables().tables:
                    dataset = ds.dataset(parquet_path)
                    t = mem_db.create_table(table_name, data=dataset)
                else:
                    t = mem_db.open_table(table_name)
                return t.search().where(cond_str).to_list()
            except Exception:
                return []
        if table is None:
            return []
        try:
            return table.search().where(cond_str).to_list()
        except Exception:
            return []

    for res in results:
        frag_id = res["id"]
        session_id = res["session_id"]
        safe_sess = _escape_sql_literal(session_id)
        parent_id = res["parent_id"]
        source_db = res.get("filename") or res.get("source", "")

        uid = f"{session_id}_{frag_id}"
        if uid in seen_ids:
            continue

        if res["type"] not in ("session_history", "expert_knowledge", "foundation_knowledge"):
            expanded_results.append(res)
            seen_ids.add(uid)
            continue

        if parent_id is not None:
            try:
                cond_parent = f"session_id = '{safe_sess}' AND fragment_id = {parent_id}"
                parent_rows = query_fragments(source_db, cond_parent)
            except Exception:
                cond_parent = f"session_id = '{safe_sess}' AND sqlite_id = {parent_id}"
                parent_rows = query_fragments(source_db, cond_parent)

            parent_content = parent_rows[0]["content"] if parent_rows else ""

            try:
                cond_adj = (
                    f"session_id = '{safe_sess}' AND parent_id = {parent_id} "
                    f"AND fragment_id >= {frag_id - 1} AND fragment_id <= {frag_id + 1}"
                )
                adjacent = query_fragments(source_db, cond_adj)
            except Exception:
                cond_adj = (
                    f"session_id = '{safe_sess}' AND parent_id = {parent_id} "
                    f"AND sqlite_id >= {frag_id - 1} AND sqlite_id <= {frag_id + 1}"
                )
                adjacent = query_fragments(source_db, cond_adj)

            adjacent.sort(key=lambda x: x.get("fragment_id", x.get("sqlite_id", 0)))
            combined = []
            if parent_content:
                combined.append(f"[OVERARCHING PARENT SUMMARY]\n{parent_content}")
            for r in adjacent:
                combined.append(r["content"])
                seen_ids.add(f"{session_id}_{r.get('fragment_id', r.get('sqlite_id'))}")

            res["content"] = "\n\n---\n\n".join(combined)
            expanded_results.append(res)
        else:
            try:
                cond_adj = (
                    f"session_id = '{safe_sess}' "
                    f"AND fragment_id >= {frag_id - 1} AND fragment_id <= {frag_id + 1}"
                )
                adjacent = query_fragments(source_db, cond_adj)
            except Exception:
                cond_adj = (
                    f"session_id = '{safe_sess}' "
                    f"AND sqlite_id >= {frag_id - 1} AND sqlite_id <= {frag_id + 1}"
                )
                adjacent = query_fragments(source_db, cond_adj)

            adjacent = [r for r in adjacent if r.get("parent_id") is None]
            adjacent.sort(key=lambda x: x.get("fragment_id", x.get("sqlite_id", 0)))

            combined = []
            for r in adjacent:
                combined.append(r["content"])
                seen_ids.add(f"{session_id}_{r.get('fragment_id', r.get('sqlite_id'))}")

            res["content"] = "\n\n---\n\n".join(combined)
            expanded_results.append(res)

    return expanded_results


def perform_search_internal(
    query: str,
    top_k: int = 10,
    session_filter: Optional[str] = None,
    db_path: str = "./memory_lance",
    embedding_fn: Optional[Callable[[str], Optional[List[float]]]] = None,
):
    """Execute hybrid vector + Tantivy FTS search with optional FlashRank reranking."""
    try:
        query_vec = (
            embedding_fn(query)
            if embedding_fn is not None
            else get_embedding(query, task_type="RETRIEVAL_QUERY")
        )
    except Exception:
        query_vec = None

    if not query_vec:
        print("\n[NOTICE] Semantic Engine Offline: Falling back to exact-keyword (Lexical) search.\n")

    try:
        backend = VectorBackend(path=db_path)
        results = backend.search(
            query_vec, query, top_k=top_k, session_filter=session_filter
        )
    except Exception as e:
        print(f"\n[!] LanceDB Search Error: {e}")
        results = []

    results = expand_sandwich_context(results, db_path=db_path)

    try:
        from flashrank import Ranker, RerankRequest

        cache_dir = os.path.join(
            os.path.expanduser("~"), ".cache", "aim_memory", "flashrank_cache"
        )
        os.makedirs(cache_dir, exist_ok=True)
        ranker = Ranker(model_name="ms-marco-MiniLM-L-12-v2", cache_dir=cache_dir)

        passages = [
            {"id": str(r.get("id")), "text": r.get("content", ""), "meta": r}
            for r in results
        ]
        if passages:
            reranked = ranker.rerank(RerankRequest(query=query, passages=passages))
            final_results = []
            for r in reranked:
                meta = r["meta"]
                meta["score"] = float(
                    calculate_temporal_decay(float(r["score"]), meta.get("timestamp"))
                )
                final_results.append(meta)
            results = final_results
    except ImportError:
        pass

    results.sort(key=lambda x: x.get("score", 0), reverse=True)
    return results[:top_k]


def perform_search(query, top_k=10, show_context=False, db_path="./memory_lance"):
    return perform_search_internal(query, top_k=top_k, db_path=db_path)


def main():
    parser = argparse.ArgumentParser(
        description="A.I.M. Autonomous Knowledge Retriever (Native LanceDB/Parquet)"
    )
    parser.add_argument("query", nargs="*", help="The search query")
    parser.add_argument("--db", default="./memory_lance", help="Path to LanceDB database")
    parser.add_argument("--top_k", type=int, default=10, help="Number of results")
    parser.add_argument("--session", help="Filter by specific session ID")
    parser.add_argument("--map", action="store_true", help="Print the knowledge map")

    args = parser.parse_args()

    if args.map:
        print_knowledge_map(db_path=args.db)
        sys.exit(0)

    query = " ".join(args.query)
    if not query:
        print("[ERROR] No query provided.")
        sys.exit(1)

    results = perform_search_internal(
        query, top_k=args.top_k, session_filter=args.session, db_path=args.db
    )
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
