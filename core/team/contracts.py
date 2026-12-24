"""The structures passed between steps. An answer that does not fit is refused, and the step is tried once more with the reason."""
from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ContractError(ValueError):
    """The answer of a model did not fit what the step must return."""


class _Base(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


class JobRequest(_Base):
    recipe: str
    topic: str = Field("", max_length=400)          # what it is about, for jobs that start from an idea
    notes: str = Field("", max_length=4000)
    source_path: Optional[str] = None                # a file in the content folder
    source_text: Optional[str] = None                # or text pasted in
    link: Optional[str] = None
    project: Optional[str] = None
    options: Dict[str, Any] = {}


class Source(_Base):
    n: int
    title: str
    url: Optional[str] = None
    kind: str = "paper"
    year: Optional[int] = None
    venue: Optional[str] = None
    authors: List[str] = []
    snippet: str = ""
    material: Optional[str] = None                   # its name in the library, when it came from there


class Finding(_Base):
    text: str = Field(min_length=10)
    sources: List[int] = Field(min_length=1)


class ResearchNotes(_Base):
    findings: List[Finding] = Field(min_length=1)
    gaps: List[str] = []
    sources: List[Source] = []
    library_used: List[str] = []                     # library items a finding rests on
    web_searched: bool = True
    left_out: List[str] = []                         # findings dropped because their source number does not exist


class Section(_Base):
    heading: str = Field(min_length=3, max_length=120)
    point: str = Field(min_length=10)
    sources: List[int] = []


class Outline(_Base):
    title: str = Field(min_length=5, max_length=200)
    angle: str = Field(min_length=10)
    audience: str = ""
    sections: List[Section] = Field(min_length=3, max_length=10)
    to_check: List[str] = []


class Draft(_Base):
    platform: str
    parts: List[str] = Field(min_length=1)           # one text, or the posts of a thread
    link: Optional[str] = None
    title: Optional[str] = None
    written_by: str = ""                             # agent_id of whoever worded it last
    notes: List[str] = []

    @field_validator("parts")
    @classmethod
    def _not_empty(cls, v):
        v = [p.strip() for p in v if p and p.strip()]
        if not v:
            raise ValueError("there is no text in the answer")
        return v

    @property
    def text(self) -> str:
        return "\n\n".join(self.parts)


class Problem(_Base):
    kind: Literal["rule", "length", "link", "citation", "number", "unsupported", "voice", "private", "address", "style", "unclear"]
    what: str
    quote: str = ""
    serious: bool = False
    part: int = 0
    found_by: Literal["code", "model"] = "code"


class Fix(_Base):
    what: str
    before: str = ""
    after: str = ""
    part: int = 0


class QaReport(_Base):
    platform: str
    verdict: Literal["clean", "look", "stop"]        # clean: nothing found; look: you decide; stop: serious, do not use as it is
    problems: List[Problem] = []
    fixes: List[Fix] = []
    checked_by_model: bool = False
    note: str = ""
    sha256: str = ""                                 # of the text this report is about
