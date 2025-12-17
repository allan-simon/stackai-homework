"""Base repository class with generic type support."""

from abc import ABC, abstractmethod
from typing import Any, Generic, TypeVar

import aiosqlite

from ..storage.database import Database

T = TypeVar("T")


class BaseRepository(ABC, Generic[T]):
    """Generic base repository for database operations.

    Type parameter T represents the domain model type.
    Uses Python 3.12+ type parameter syntax for cleaner generics.
    """

    def __init__(self, db: Database):
        """Initialize repository with database connection.

        Args:
            db: Database instance for connection management
        """
        self.db = db

    @abstractmethod
    async def create(self, entity: T) -> T:
        """Create a new entity in the database.

        Args:
            entity: Entity to create

        Returns:
            Created entity
        """
        ...

    @abstractmethod
    async def get_by_id(self, entity_id: str) -> T | None:
        """Retrieve an entity by its ID.

        Args:
            entity_id: ID of the entity

        Returns:
            Entity if found, None otherwise
        """
        ...

    @abstractmethod
    async def update(self, entity: T) -> T:
        """Update an existing entity.

        Args:
            entity: Entity with updated values

        Returns:
            Updated entity
        """
        ...

    @abstractmethod
    async def delete(self, entity_id: str) -> bool:
        """Delete an entity by its ID.

        Args:
            entity_id: ID of the entity to delete

        Returns:
            True if deleted, False if not found
        """
        ...

    @abstractmethod
    async def list_all(self) -> list[T]:
        """Retrieve all entities.

        Returns:
            List of all entities
        """
        ...

    async def exists(self, entity_id: str) -> bool:
        """Check if an entity exists by its ID.

        Args:
            entity_id: ID of the entity

        Returns:
            True if exists, False otherwise
        """
        entity = await self.get_by_id(entity_id)
        return entity is not None

    def _row_to_dict(self, row: aiosqlite.Row) -> dict[str, Any]:
        """Convert a database row to a dictionary.

        Args:
            row: Database row

        Returns:
            Dictionary representation
        """
        return {key: row[key] for key in row.keys()}
