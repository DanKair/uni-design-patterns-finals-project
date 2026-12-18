"""
PATTERN: Repository (+ Generics)

A repository is the ONLY place that talks to the database for a given model.
Services ask "give me product 5" — they never build SQL themselves.

`BaseRepository[T]` holds the CRUD code that every model needs, written once.
Concrete repositories inherit it and add model-specific queries (Open/Closed).
"""
from typing import Generic, Optional, Sequence, Type, TypeVar

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from core.database import Base

ModelT = TypeVar("ModelT", bound=Base)


class BaseRepository(Generic[ModelT]):
    model: Type[ModelT]  # set by each subclass

    def __init__(self, db: Session):
        self.db = db

    def get(self, entity_id) -> Optional[ModelT]:
        return self.db.get(self.model, entity_id)

    def list(self, limit: int = 100, offset: int = 0) -> Sequence[ModelT]:
        return self.db.execute(select(self.model).offset(offset).limit(limit)).scalars().all()

    def count(self) -> int:
        return self.db.execute(select(func.count()).select_from(self.model)).scalar_one()

    def add(self, entity: ModelT) -> ModelT:
        """Stages the object. The SERVICE decides when to commit (it owns the transaction)."""
        self.db.add(entity)
        self.db.flush()  # assigns the auto-generated id without committing
        return entity

    def delete(self, entity: ModelT) -> None:
        self.db.delete(entity)
