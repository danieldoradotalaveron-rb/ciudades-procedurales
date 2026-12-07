"""Session state in files: scenes/<slug>/studio/{decisions,questions,jobs}.jsonl, states/, proposals/, head.json.

The decision tree: every choice is a node {id, parent, stage, round, title, patch, by, keys, ts}; its full scene.json
is kept in states/<id>.json (a few KB), so going back to any node is restoring a file. `cli version` (which pins
multi-GB caches) is left to the stage gates and delivery.
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

READ_ONLY = {"paris-after-collapse"}      # the finished film: browse and fork, never write
_LOCK = threading.RLock()


class StudioError(Exception):
    pass


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


class SceneState:
    SNAP = "scene.json"                         # the file a decision snapshots (a draft snapshots draft.json)

    def __init__(self, scenes_root: Path, slug: str):
        self.slug = slug
        self.root = Path(scenes_root) / slug
        self.dir = self.root / "studio"

    # ------------------------------------------------------------------ jsonl
    def _path(self, name):
        return self.dir / name

    def _ensure_dir(self):
        self.dir.mkdir(parents=True, exist_ok=True)
        ignore = self.dir / ".gitignore"
        if not ignore.exists():
            ignore.write_text("*\n!.gitignore\n")             # session data stays out of git (examples go in with -f)

    def append(self, name: str, row: dict) -> dict:
        with _LOCK:
            self._ensure_dir()
            with self._path(name).open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
        return row

    def rows(self, name: str) -> list[dict]:
        p = self._path(name)
        if not p.exists():
            return []
        out = []
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.strip():
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    pass                      # a torn last line after a crash must not lock the session
        return out

    @property
    def read_only(self) -> bool:
        return self.slug in READ_ONLY

    # ------------------------------------------------------------------ the decision tree
    def decisions(self) -> list[dict]:
        return self.rows("decisions.jsonl")

    def head(self) -> str | None:
        p = self._path("head.json")
        return json.loads(p.read_text()).get("id") if p.exists() else None

    def _set_head(self, node_id):
        self._ensure_dir()
        self._path("head.json").write_text(json.dumps({"id": node_id}) + "\n")

    def _check_writable(self):
        if self.read_only:
            raise StudioError(f"{self.slug} is read-only; fork it first")

    def commit(self, stage: str, title: str, patch: dict, *, by: str = "user", round_id: str | None = None,
               apply_fn=None, keys_fn=None, **extra) -> dict:
        """Apply ``patch`` to scene.json (through ``apply_fn(slug, patch)``, default src.agent.patch.apply_patch),
        snapshot it and record the node as a child of the current head."""
        self._check_writable()
        with _LOCK:
            if apply_fn is None:
                from src.agent.patch import apply_patch
                apply_fn = apply_patch
            if patch:
                res = apply_fn(self.slug, patch)
                if isinstance(res, dict) and not res.get("ok", True):
                    raise StudioError("the patch does not validate: " + "; ".join(res.get("errors", [])[:3]))
            nodes = self.decisions()
            node_id = f"d{len(nodes) + 1:04d}"
            self._ensure_dir()
            (self.dir / "states").mkdir(parents=True, exist_ok=True)
            (self.dir / "states" / f"{node_id}.json").write_text((self.root / self.SNAP).read_text())
            node = {"id": node_id, "parent": self.head(), "stage": stage, "round": round_id, "title": title,
                    "patch": patch, "by": by, "ts": now(), "keys": keys_fn(self.slug) if keys_fn else None, **extra}
            self.append("decisions.jsonl", node)
            self._set_head(node_id)
            return node

    def checkout(self, node_id: str, validate_fn=None) -> dict:
        """Restore the scene.json of ``node_id`` (validated) and make it the head; the next commit branches from it."""
        self._check_writable()
        with _LOCK:
            node = next((n for n in self.decisions() if n["id"] == node_id), None)
            snap = self.dir / "states" / f"{node_id}.json"
            if node is None or not snap.exists():
                raise StudioError(f"unknown decision {node_id}")
            raw = json.loads(snap.read_text())
            if validate_fn is None:
                from src.agent.patch import validate_raw
                validate_fn = validate_raw
            errors = validate_fn(raw, self.root)
            if errors:
                raise StudioError("the snapshot does not validate: " + "; ".join(errors[:3]))
            (self.root / self.SNAP).write_text(snap.read_text())
            self._set_head(node_id)
            return node

    def tree(self) -> dict:
        nodes = self.decisions()
        return {"head": self.head(), "nodes": nodes}

    # ------------------------------------------------------------------ questions (the tray; S4 fills it)
    def questions(self) -> list[dict]:
        """Latest state of every question: a later row with the same id replaces the earlier."""
        latest: dict[str, dict] = {}
        for r in self.rows("questions.jsonl"):
            latest[r["id"]] = {**latest.get(r["id"], {}), **r}
        return list(latest.values())

    def ask(self, question: str, options: list[dict], *, context: dict | None = None, by: str = "code",
            blocks: str | None = None, **extra) -> dict:
        qid = f"q{len({r['id'] for r in self.rows('questions.jsonl')}) + 1:04d}"
        return self.append("questions.jsonl", {"id": qid, "question": question, "options": options,
                                               "context": context or {}, "by": by, "blocks": blocks,
                                               "status": "open", "ts": now(), **extra})

    def answer(self, qid: str, choice: str | None, text: str | None = None) -> dict:
        if not any(q["id"] == qid for q in self.questions()):
            raise StudioError(f"unknown question {qid}")
        return self.append("questions.jsonl", {"id": qid, "status": "answered", "answer": choice, "text": text,
                                               "answered": now()})
