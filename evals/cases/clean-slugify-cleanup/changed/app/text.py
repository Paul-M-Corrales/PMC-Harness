def slugify(text: str) -> str:
    """Lowercase `text` and join its whitespace-separated words with hyphens."""
    words = text.lower().split()
    return "-".join(words)