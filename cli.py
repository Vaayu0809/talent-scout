import argparse
import json
import logging
import re
import uuid
from pathlib import Path

from langgraph.types import Command

from agent.graph import build_graph


def ask(payload: dict):
    if payload["type"] == "clarify":
        print("\nThe agent needs a bit more detail:")
        return [input(f"  {q}\n  > ") for q in payload["questions"]]
    print("\nProposed search plan:\n" + json.dumps(payload["plan"], indent=2))
    edit = input("Press Enter to approve, or type new title variants separated by commas:\n  > ").strip()
    return {"plan": {"title_variants": [t.strip() for t in edit.split(",") if t.strip()]}} if edit else {"approved": True}


def _detail(node: str, data: dict) -> str:
    if node == "fetch":
        return f" ({len(data.get('postings', []))} relevant postings so far)"
    if node == "broaden":
        return " (too few postings, widening the search)"
    return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("request")
    ap.add_argument("--review-plan", action="store_true", help="pause to approve the search plan")
    ap.add_argument("--user", default="cli-user")
    ap.add_argument("--out", help="folder to save brief.json, brief.md and transcript.md")
    args = ap.parse_args()
    logging.basicConfig(level=logging.WARNING, format="  note: %(message)s")
    print(f"Scouting: {args.request}  (Ctrl+C to stop)")

    graph = build_graph()
    cfg = {"configurable": {"thread_id": str(uuid.uuid4())}}
    value = {"request": args.request, "user_id": args.user, "review_plan": args.review_plan}
    while True:
        paused = None
        for update in graph.stream(value, cfg, stream_mode="updates"):  # one dict per finished node
            for node, data in update.items():
                if node == "__interrupt__":
                    paused = data[0].value
                else:
                    print(f"  done: {node}" + _detail(node, data or {}), flush=True)
        if not paused:
            break
        value = Command(resume=ask(paused))
    out = graph.get_state(cfg).values

    print("\n" + out["brief_markdown"])
    folder = Path(args.out or f"samples/{re.sub(r'[^a-z0-9]+', '_', args.request.lower()).strip('_')}")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "brief.json").write_text(json.dumps(out["brief"], indent=2, ensure_ascii=False))
    (folder / "brief.md").write_text(out["brief_markdown"])
    qa = out["brief"]["run_notes"]["questions_and_answers"]
    (folder / "transcript.md").write_text(
        f"# Run transcript\n\n**Request:** {args.request}\n\n" +
        ("\n".join(f"- **Agent asked:** {x['question']}\n  **User answered:** {x['answer']}" for x in qa)
         if qa else "The request was clear, so the agent asked no questions.") + "\n")
    print(f"Saved to {folder}/")


if __name__ == "__main__":
    main()
