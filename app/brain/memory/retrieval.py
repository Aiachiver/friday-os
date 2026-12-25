"""Small local BM25 index for saved facts and explicitly supplied documents."""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

_STOPWORDS = set("""
a an the is are was were what when where how do does did i you my me to in on
of and or for please can could would friday use tell about hai hain ka ki ke
ko se kya mujhe mera meri mere bata bta karo kro
""".split())


def tokenize(text: str) -> list[str]:
    # Keep combining marks attached to Hindi words; split snake_case keys.
    normalized = unicodedata.normalize("NFKC", text).casefold()
    words = re.findall(r"[^\W_]+(?:[\u0900-\u0903\u093a-\u094f\u0951-\u0957\u0962-\u0963][^\W_]*)*", normalized)
    return [word for word in words if len(word) > 1 and word not in _STOPWORDS]


@dataclass(frozen=True)
class Passage:
    source: str
    text: str


def retrieve(query: str, passages: list[Passage], limit: int = 5, budget: int = 2200) -> list[str]:
    terms = set(tokenize(query))
    if not terms or not passages or limit <= 0 or budget <= 0:
        return []

    documents = [Counter(tokenize(f"{p.source} {p.text}")) for p in passages]
    lengths = [sum(doc.values()) for doc in documents]
    average = max(1.0, sum(lengths) / len(documents))
    idf = {}
    for term in terms:
        count = sum(term in doc for doc in documents)
        idf[term] = math.log(1 + (len(documents) - count + 0.5) / (count + 0.5))

    def score(index: int) -> float:
        doc = documents[index]
        norm = 1.2 * (0.25 + 0.75 * lengths[index] / average)
        return sum(idf[t] * doc[t] * 2.2 / (doc[t] + norm) for t in terms if doc[t])

    scored = [(score(i), i) for i in range(len(passages))]
    scored.sort(key=lambda pair: (-pair[0], pair[1]))
    result: list[str] = []
    seen: set[str] = set()
    for relevance, index in scored:
        if relevance <= 0 or len(result) >= limit or budget <= 0:
            break
        passage = passages[index]
        line = f"[{passage.source}] {passage.text}"
        if line in seen or len(line) > budget:
            continue
        result.append(line)
        seen.add(line)
        budget -= len(line) + 1
    return result


class KnowledgeBase:
    """Only read UTF-8 text/Markdown placed directly in the knowledge folder."""

    MAX_FILES = 24
    MAX_BYTES = 64 * 1024
    CHUNK_SIZE = 700
    OVERLAP = 100

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self._cache: dict[Path, tuple[tuple[int, int], list[Passage]]] = {}

    def passages(self) -> list[Passage]:
        try:
            if self.folder.is_symlink() or not self.folder.is_dir():
                self._cache.clear()
                return []
            files = sorted(self.folder.iterdir(), key=lambda path: path.name.casefold())
        except OSError:
            self._cache.clear()
            return []

        current: dict[Path, tuple[tuple[int, int], list[Passage]]] = {}
        for path in files:
            if len(current) >= self.MAX_FILES:
                break
            if path.name.startswith(".") or path.suffix.lower() not in {".txt", ".md"}:
                continue
            try:
                if path.is_symlink() or not path.is_file():
                    continue
                stat = path.stat()
                if stat.st_size > self.MAX_BYTES:
                    continue
                fingerprint = (stat.st_mtime_ns, stat.st_size)
                cached = self._cache.get(path)
                if cached is not None and cached[0] == fingerprint:
                    current[path] = cached
                    continue
                with path.open("rb") as file:
                    raw = file.read(self.MAX_BYTES + 1)
                if len(raw) > self.MAX_BYTES:
                    continue
                text = " ".join(raw.decode("utf-8-sig").split())
                chunks = []
                for start in range(0, len(text), self.CHUNK_SIZE - self.OVERLAP):
                    end = min(len(text), start + self.CHUNK_SIZE)
                    chunks.append(Passage(f"knowledge/{path.name}", text[start:end]))
                    if end == len(text):
                        break
                current[path] = (fingerprint, chunks)
            except (OSError, UnicodeError):
                continue
        self._cache = current
        return [chunk for _, chunks in current.values() for chunk in chunks]
