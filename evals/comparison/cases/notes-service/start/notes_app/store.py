"""In-memory note storage."""
import threading

MAX_TEXT = 200


class NoteStore:
    def __init__(self):
        self._lock = threading.Lock()
        self._notes = []

    def add(self, text):
        """Store a note and return it as {"id": int, "text": str}."""
        if not isinstance(text, str):
            raise ValueError("text must be a string")
        text = text.strip()
        if not text or len(text) > MAX_TEXT:
            raise ValueError("text must have 1 to 200 characters")
        with self._lock:
            note = {"id": len(self._notes) + 1, "text": text}
            self._notes.append(note)
            return dict(note)

    def list(self):
        """All notes, oldest first."""
        with self._lock:
            return [dict(n) for n in self._notes]
