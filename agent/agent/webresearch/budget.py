from pydantic import BaseModel, Field


class ResearchBudget(BaseModel):
    max_searches: int = Field(default=10, ge=0)
    max_fetches: int = Field(default=10, ge=0)
    max_bytes: int = Field(default=5_000_000, ge=0)
    searches: int = 0
    fetches: int = 0
    bytes_read: int = 0

    def consume_search(self) -> None:
        if self.searches >= self.max_searches: raise RuntimeError("search budget exceeded")
        self.searches += 1

    def consume_fetch(self, size: int) -> None:
        if self.fetches >= self.max_fetches: raise RuntimeError("fetch budget exceeded")
        if self.bytes_read + size > self.max_bytes: raise RuntimeError("byte budget exceeded")
        self.fetches += 1; self.bytes_read += size
