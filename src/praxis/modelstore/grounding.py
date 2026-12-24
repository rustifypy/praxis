"""Grounding: what a ref says about how its model is to be read, kept beside the model.

A ref carries markdown under `grounding/` that the store saves and serves with it and Cube never
compiles. Three kinds, one directory each, one level deep:

- **rules** — a business rule or definition. `type: always` (the default) is in every prompt;
  `type: agent_requested` is listed by name and description and read on request.
- **skills** — how to answer a kind of question, listed and read on request.
- **certified queries** — a Cube query someone checked, with the phrasings it answers
  (`user_request`), offered beside `search_model`'s answer when a question matches.

What is in force is whatever the ref holds when a turn starts: there is no other copy. This module
is pure — files in, artefacts and problems out — so what a malformed file means is decided once,
for the agent, the editor and validation alike.
"""

import json
from dataclasses import dataclass, field
from pathlib import PurePosixPath

import yaml
from pydantic import ValidationError
from rapidfuzz import fuzz

from .schema import CubeQuery

ROOT = "grounding"
KINDS = ("rules", "skills", "certified_queries")

# What every always-rule together may cost each turn. Past it validation says so, rather than
# the prompt silently dropping a rule nobody then knows is not in force.
ALWAYS_LIMIT = 6_000

# Certified queries offered for one question, and how close a phrasing must be to be offered.
MATCH_LIMIT = 3
MATCH_THRESHOLD = 45

RULE_TYPES = ("always", "agent_requested")


def path_rule(path: str) -> str:
    """Why `path` cannot be a grounding file, or `''` when it can: `grounding/<kind>/<name>.md`."""
    parts = PurePosixPath(path).parts
    if len(parts) != 3 or parts[0] != ROOT or parts[1] not in KINDS or not parts[2].endswith(".md"):
        return f"a grounding file is {ROOT}/<{'|'.join(KINDS)}>/<name>.md"
    return ""


@dataclass(frozen=True)
class Artefact:
    kind: str
    name: str
    body: str
    path: str
    meta: dict = field(default_factory=dict)

    @property
    def description(self) -> str:
        return str(self.meta.get("description") or "").strip()

    @property
    def always(self) -> bool:
        return self.kind == "rules" and self.meta.get("type", "always") == "always"

    @property
    def user_request(self) -> str:
        return str(self.meta.get("user_request") or "").strip()

    @property
    def fenced(self) -> str:
        """A certified query's JSON: the first fenced block, or the whole body without one."""
        if "```" not in self.body:
            return self.body.strip()
        return self.body.split("```")[1].removeprefix("json").strip()

    @property
    def query(self) -> dict | None:
        try:
            parsed = json.loads(self.fenced)
        except ValueError:
            return None
        return parsed if isinstance(parsed, dict) else None


def _parse(path: str, text: str) -> tuple[Artefact | None, str]:
    kind = PurePosixPath(path).parts[1]
    meta: dict = {}
    body = text
    if text.startswith("---"):
        head, sep, rest = text[3:].partition("\n---")
        if not sep:
            return None, f"{path}: the frontmatter opened with --- is never closed"
        try:
            loaded = yaml.safe_load(head)
        except yaml.YAMLError as exc:
            return None, f"{path}: the frontmatter is not YAML ({str(exc).splitlines()[0]})"
        if loaded is not None and not isinstance(loaded, dict):
            return None, f"{path}: the frontmatter must be keys and values"
        meta = loaded or {}
        body = rest.partition("\n")[2]
    name = str(meta.get("name") or PurePosixPath(path).stem).strip()
    return Artefact(kind=kind, name=name, body=body.strip(), path=path, meta=meta), ""


class Grounding:
    def __init__(self, files: dict[str, str]):
        self.artefacts: list[Artefact] = []
        # Problems found reading the files, before any rule about what they say.
        self.unread: list[str] = []
        for path in sorted(files):
            if not path.startswith(f"{ROOT}/"):
                continue
            if why := path_rule(path):
                self.unread.append(f"{path}: not read — {why}")
                continue
            artefact, problem = _parse(path, files[path])
            if artefact is None:
                self.unread.append(problem)
            else:
                self.artefacts.append(artefact)

    def of(self, kind: str) -> list[Artefact]:
        return [artefact for artefact in self.artefacts if artefact.kind == kind]

    @property
    def always(self) -> list[Artefact]:
        return [artefact for artefact in self.of("rules") if artefact.always]

    @property
    def on_request(self) -> list[Artefact]:
        """Rules not in every prompt, and every skill: what `load_grounding` reads."""
        return [a for a in self.of("rules") if not a.always] + self.of("skills")

    @property
    def certified(self) -> list[Artefact]:
        return self.of("certified_queries")

    def __bool__(self) -> bool:
        return bool(self.artefacts)

    def find(self, name: str) -> Artefact | None:
        """A rule or skill by name. Certified queries are offered, never asked for."""
        wanted = name.strip().lower()
        return next(
            (a for a in self.of("rules") + self.of("skills") if a.name.lower() == wanted), None
        )

    def matching(self, question: str) -> list[Artefact]:
        def text(artefact: Artefact) -> str:
            return f"{artefact.user_request} {artefact.description} {artefact.name}".lower()

        scored = [(fuzz.token_set_ratio(question.lower(), text(a)), a) for a in self.certified]
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [a for score, a in scored[:MATCH_LIMIT] if score > MATCH_THRESHOLD]

    def problems(self) -> list[str]:
        """What makes this grounding wrong, as sentences someone can act on. Each is a warning
        at validation: grounding never stops a model from being deployed."""
        out = list(self.unread)
        seen: dict[str, str] = {}
        for artefact in self.of("rules") + self.of("skills"):
            key = artefact.name.lower()
            if key in seen:
                out.append(
                    f"{artefact.path}: the name {artefact.name!r} is also {seen[key]}'s — "
                    "load_grounding could not tell them apart"
                )
            seen.setdefault(key, artefact.path)
        for artefact in self.artefacts:
            if not artefact.body:
                out.append(f"{artefact.path}: has no body, so it says nothing")
        for artefact in self.of("rules"):
            kind = artefact.meta.get("type", "always")
            if kind not in RULE_TYPES:
                out.append(f"{artefact.path}: type {kind!r} is not one of {', '.join(RULE_TYPES)}")
        for artefact in self.on_request:
            if not artefact.description:
                out.append(
                    f"{artefact.path}: needs a description — it is all the agent sees before "
                    "deciding to read it"
                )
        for artefact in self.certified:
            if artefact.query is None:
                out.append(f"{artefact.path}: the body is not one JSON Cube query")
            else:
                try:
                    CubeQuery.model_validate(artefact.query)
                except ValidationError as exc:
                    first = exc.errors()[0]
                    where = ".".join(str(part) for part in first["loc"]) or "the query"
                    out.append(f"{artefact.path}: not a Cube query — {where}: {first['msg']}")
            if not artefact.user_request:
                out.append(f"{artefact.path}: needs user_request — the phrasings it is matched on")
        size = sum(len(a.body) for a in self.always)
        if size > ALWAYS_LIMIT:
            out.append(
                f"the always-rules are {size:,} characters together, past the {ALWAYS_LIMIT:,} "
                "every turn can carry; make some agent_requested"
            )
        return out


async def load(store, ref: str) -> Grounding:
    """The grounding `ref` holds now. Read through the store's process-wide file cache, which a
    deploy clears, so a deployed rule is in force from the next turn."""
    return Grounding(await store.files(ref))
