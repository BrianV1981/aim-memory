#!/usr/bin/env python3
import argparse
import sys

from aim_memory import MemoryClient, __version__


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="A.I.M. Memory Module - Standalone RAG 5.21 CLI"
    )
    parser.add_argument(
        "--version", action="version", version=f"aim-memory {__version__}"
    )
    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    search_parser = subparsers.add_parser(
        "search", help="Execute a Hybrid Search against the LanceDB engine"
    )
    search_parser.add_argument("query", type=str, help="The search query")
    search_parser.add_argument(
        "--db", type=str, default="./memory_lance", help="Path to LanceDB database"
    )
    search_parser.add_argument(
        "--top_k", type=int, default=10, help="Number of results to return"
    )
    search_parser.add_argument(
        "--session", type=str, default=None, help="Filter by specific session ID"
    )

    args = parser.parse_args(argv)

    if args.command == "search":
        client = MemoryClient(db_path=args.db)
        results = client.search(
            query=args.query, top_k=args.top_k, session_filter=args.session
        )

        print("\n=== A.I.M. SEARCH RESULTS ===")
        for i, res in enumerate(results):
            print(
                f"\n[Rank {i + 1}] Score: {res.get('score', 0):.4f} | Session: {res.get('session_id')}"
            )
            print(f"{res.get('content')}")
            print("-" * 40)

        if not results:
            print("\nNo results found.")
        return 0

    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
