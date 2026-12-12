"""What the editor sends and receives.

`extra="forbid"` on the bodies on purpose: a renamed field in the browser fails loudly here
instead of acting on a ref nobody meant.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class NewRef(BaseModel):
    """A new ref, copied from another. `selection` is what it copies: everything, the
    `warehouses` listed, or the `entities` listed (one warehouse's cubes and views)."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    name: str
    label: str = ""
    description: str = ""
    # `from`, the word the plan and the form use; a Python keyword, hence the alias.
    from_ref: str = Field(default="", alias="from")
    selection: Literal["everything", "warehouses", "entities"] = "everything"
    warehouses: list[str] = []
    entities: list[str] = []


class RefPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str | None = None
    description: str | None = None


class SaveRef(BaseModel):
    """Save the ref's draft. `force` saves a model that newly breaks saved queries, and
    overrides nothing else."""

    model_config = ConfigDict(extra="forbid")

    force: bool = False


class Message(BaseModel):
    ref: str


class Draft(BaseModel):
    """Which ref a check or a discard is about."""

    model_config = ConfigDict(extra="forbid")

    ref: str
    # Discard only. None is the whole draft; a path is one file.
    path: str | None = None


class FileBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ref: str
    text: str


class Question(BaseModel):
    """One message to the editor agent.

    Nothing about the model travels with it: the agent reads the ref's draft, which is where
    every unsaved edit already lives.
    """

    question: str
