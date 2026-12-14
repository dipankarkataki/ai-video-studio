"""The knowledge graph (T32): how the stored records hang together - videos and stories by genre, lessons by the video
they came from, plans by the video that was made. Built from the records each time; there is no second store.
"""
from typing import List


def build(docs: List[dict]) -> dict:
    """{nodes: {id: record}, edges: [(a, b, relation)]} from retrieval.documents()."""
    nodes = {d["id"]: d for d in docs}
    edges = []
    for d in docs:
        for other in d.get("links") or []:
            if other in nodes and other != d["id"]:
                edges.append((d["id"], other, "about"))
        if d["id"].startswith("lesson:"):
            source = str(d.get("source") or "").lower()
            edges += [(d["id"], v["id"], "learned from") for v in docs
                      if v["id"].startswith("video:") and len(v["title"]) > 3 and v["title"].lower() in source]
    return {"nodes": nodes, "edges": edges}


def neighbours(graph: dict, ids: List[str], limit: int = 6) -> List[dict]:
    """Records joined to any of `ids` and not among them, the most connected first."""
    seen: dict = {}
    for a, b, _ in graph["edges"]:
        for near, far in ((a, b), (b, a)):
            if near in ids and far not in ids:
                seen[far] = seen.get(far, 0) + 1
    return [graph["nodes"][i] for i in sorted(seen, key=lambda i: (-seen[i], i))[:limit]]
