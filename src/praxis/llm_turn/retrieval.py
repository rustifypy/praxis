import json

from rapidfuzz import fuzz

from ..modelstore.catalog import Catalog, Entity
from ..modelstore.definitions import warehouse_of
from ..modelstore.grounding import Artefact


class LexicalRetriever:
    def __init__(self, catalog: Catalog):
        self.catalog = catalog

    def search(self, question: str, limit: int = 3) -> list[Entity]:
        # Views first: they are the governed consumption surface. A cube whose every member a view
        # re-exports stays behind it — but a member no view carries can only be found on its
        # cube, so that cube is searched too. Otherwise, with any view present, such members are
        # never returned, and an agent that cannot find them types the data itself.
        uncovered = [
            cube
            for cube in self.catalog.cubes
            # Segments aside: a view does not re-export them, and a cube's filter preset is not
            # a column anyone is looking for.
            if any(
                member.id not in self.catalog.exposure
                for member in cube.members
                if member.kind != "segment"
            )
        ]
        pool = [*self.catalog.views, *uncovered] or self.catalog.entities
        scored = [
            (fuzz.token_set_ratio(question.lower(), entity.search_text.lower()), entity)
            for entity in pool
        ]
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [entity for _, entity in scored[:limit]]


def render(entities: list[Entity]) -> str:
    blocks = []
    for entity in entities:
        kind = "view" if entity.is_view else "cube"
        key = warehouse_of(entity.name)
        # The key, so the agent can tell two warehouses apart before the gate does it for them.
        head = f"## {entity.name} ({kind}" + (f", warehouse `{key}`)" if key else ")")
        if entity.description:
            head += f"\n{entity.description}"
        if entity.ai_context:
            head += f"\nAgent note: {entity.ai_context}"
        lines = [
            head,
            "",
            "| member | kind | type | notes | valid operators |",
            "|---|---|---|---|---|",
        ]
        for member in entity.members:
            notes = " ".join(filter(None, [member.description, member.ai_context]))
            if member.granularities:
                notes += f" (granularities: {', '.join(member.granularities)})"
            lines.append(
                f"| {member.id} | {member.kind} | {member.type} | {notes.strip() or '-'} | "
                f"{', '.join(member.valid_operators) or '-'} |"
            )
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def render_certified(matches: list[Artefact]) -> str:
    """Certified queries matched to a question, to follow `render`'s answer. Empty for none."""
    if not matches:
        return ""
    blocks = []
    for artefact in matches:
        # Reformatted when it parses, verbatim when it does not: a query that is not JSON is
        # still worth showing, and validation is where it is called broken.
        parsed = artefact.query
        query = json.dumps(parsed, indent=2) if parsed is not None else artefact.fenced
        head = f"### {artefact.name}"
        if artefact.description:
            head += f"\n{artefact.description}"
        if artefact.user_request:
            head += f"\nAnswers questions like: {artefact.user_request}"
        blocks.append(f"{head}\n```json\n{query}\n```")
    return (
        "\n\n## Certified queries that may fit\n\nChecked by the people who own this model. "
        "When one answers the question, run it as it is or change only what the question "
        "changes.\n\n" + "\n\n".join(blocks)
    )
