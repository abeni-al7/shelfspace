"""Organic search over the synthetic catalog. Deliberately simple: the project is about the sponsored side."""

from __future__ import annotations

from dataclasses import dataclass, field

from .auction import words


@dataclass(frozen=True)
class Product:
    id: str
    title: str
    brand: str
    category: str
    price_cents: int
    popularity: float
    words: frozenset[str] = field(default=frozenset(), compare=False, repr=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "words", frozenset(words(f"{self.title} {self.brand} {self.category}")))


def organic(products: list[Product], query: str, category: str | None, limit: int = 12) -> list[Product]:
    q = words(query)
    scored = []
    for p in products:
        if category and p.category != category:
            continue
        hit = len(q & p.words)
        if q and hit == 0:
            continue
        scored.append((hit + 0.5 * p.popularity, p.id, p))
    scored.sort(key=lambda t: (-t[0], t[1]))
    return [p for _, _, p in scored[:limit]]
