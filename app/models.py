from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import List, Literal, Optional
from uuid import uuid4

Role = Literal["user", "assistant", "system"]


def _now_iso() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


@dataclass
class ChatMessage:
    role: Role
    content: str
    id: str = field(default_factory=lambda: uuid4().hex)
    created_at: str = field(default_factory=_now_iso)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "role": self.role,
            "content": self.content,
            "created_at": self.created_at,
        }


@dataclass
class ImageRecord:
    page: int
    mime_type: str
    data_url: str
    rendered: bool = False
    description: Optional[str] = None
    judge_score: Optional[int] = None
    id: str = field(default_factory=lambda: uuid4().hex)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "page": self.page,
            "mime_type": self.mime_type,
            "data_url": self.data_url,
            "rendered": self.rendered,
            "description": self.description,
            "judge_score": self.judge_score,
        }


@dataclass
class Session:
    id: str
    created_at: str = field(default_factory=_now_iso)
    messages: List[ChatMessage] = field(default_factory=list)
    images: List[ImageRecord] = field(default_factory=list)

    def serialize(self) -> dict:
        return {
            "session_id": self.id,
            "created_at": self.created_at,
            "messages": [m.to_dict() for m in self.messages],
            "images": [img.to_dict() for img in self.images],
        }
