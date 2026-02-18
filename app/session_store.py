from __future__ import annotations

from threading import Lock
from typing import Dict, Iterable, List, Optional
from uuid import uuid4

from .models import ChatMessage, ImageRecord, Session


class SessionStore:
    """In-memory storage for chat sessions and image metadata."""

    def __init__(self) -> None:
        self._sessions: Dict[str, Session] = {}
        self._lock = Lock()

    def create(self) -> Session:
        session_id = uuid4().hex
        session = Session(id=session_id)
        with self._lock:
            self._sessions[session_id] = session
        return session

    def get(self, session_id: Optional[str]) -> Optional[Session]:
        if session_id is None:
            return None
        return self._sessions.get(session_id)

    def get_or_create(self, session_id: Optional[str]) -> Session:
        existing = self.get(session_id)
        if existing:
            return existing
        return self.create()

    def add_message(self, session_id: str, role: str, content: str) -> ChatMessage:
        session = self._sessions[session_id]
        message = ChatMessage(role=role, content=content)
        with self._lock:
            session.messages.append(message)
        return message

    def add_images(self, session_id: str, images: Iterable[ImageRecord]) -> List[ImageRecord]:
        session = self._sessions[session_id]
        with self._lock:
            session.images.extend(images)
            return list(images)

    def snapshot(self, session_id: str) -> dict:
        return self._sessions[session_id].serialize()

    def list_sessions(self) -> List[dict]:
        return [session.serialize() for session in self._sessions.values()]


store = SessionStore()
