"""Metadata filtering service with advanced operator support.

This module provides comprehensive metadata filtering for search results,
supporting various comparison operators beyond simple equality.
"""

from typing import Any


class FilterOperator:
    """Supported filter operators for metadata filtering.

    Operators:
        eq: Equal (default if no operator specified)
        ne: Not equal
        gt: Greater than
        gte: Greater than or equal
        lt: Less than
        lte: Less than or equal
        in: Value in list
        contains: List contains value (for array fields)
        substring: String contains substring (for string fields)
    """

    EQ = "eq"
    NE = "ne"
    GT = "gt"
    GTE = "gte"
    LT = "lt"
    LTE = "lte"
    IN = "in"
    CONTAINS = "contains"
    SUBSTRING = "substring"

    ALL_OPERATORS = {EQ, NE, GT, GTE, LT, LTE, IN, CONTAINS, SUBSTRING}


class FilterService:
    """Service for evaluating metadata filters with operator support.

    The filter syntax supports two formats:

    1. Simple equality (backward compatible):
       {"author": "John Doe", "year": 2024}

    2. Operator-based (new):
       {
           "year": {"gte": 2024},
           "tags": {"contains": "python"},
           "status": {"ne": "archived"}
       }

    Nested paths are supported using dot notation:
       {"author.name": "John", "metadata.created_at": {"gt": "2024-01-01"}}

    Example:
        >>> filter_service = FilterService()
        >>> metadata = {"year": 2024, "tags": ["python", "fastapi"]}
        >>> filters = {"year": {"gte": 2023}, "tags": {"contains": "python"}}
        >>> filter_service.matches_filters(metadata, filters)
        True
    """

    def matches_filters(self, metadata: dict[str, Any], filters: dict[str, Any]) -> bool:
        """Check if metadata matches all provided filters.

        All filters must match (AND logic). If any filter doesn't match,
        returns False immediately.

        Args:
            metadata: Chunk metadata to check
            filters: Filter conditions to apply

        Returns:
            True if all filters match, False otherwise

        Example:
            >>> metadata = {"author": "John", "year": 2024, "tags": ["python"]}
            >>> filters = {"author": "John", "year": {"gte": 2023}}
            >>> filter_service.matches_filters(metadata, filters)
            True
        """
        for field_path, condition in filters.items():
            # Check if field exists in metadata (to distinguish None value vs missing field)
            field_exists = self._field_exists(metadata, field_path)
            actual_value = self._get_nested_value(metadata, field_path)

            # Check if condition is operator-based or simple equality
            if isinstance(condition, dict) and any(
                op in condition for op in FilterOperator.ALL_OPERATORS
            ):
                # Operator-based filtering
                if not self._evaluate_operator_condition(
                    actual_value, condition, field_path, field_exists
                ):
                    return False
            else:
                # Simple equality (backward compatible)
                if not self._evaluate_equality(actual_value, condition, field_exists):
                    return False

        return True

    def _evaluate_operator_condition(
        self, actual_value: Any, condition: dict[str, Any], field_path: str, field_exists: bool
    ) -> bool:
        """Evaluate an operator-based condition.

        Args:
            actual_value: The actual value from metadata
            condition: Dictionary with operator as key (e.g., {"gte": 2024})
            field_path: Field path for error context
            field_exists: Whether the field exists in metadata

        Returns:
            True if condition matches, False otherwise
        """
        for operator, expected_value in condition.items():
            if operator not in FilterOperator.ALL_OPERATORS:
                # Not a recognized operator, skip or treat as nested field
                continue

            result = self._apply_operator(actual_value, operator, expected_value, field_exists)
            if not result:
                return False

        return True

    def _apply_operator(
        self, actual_value: Any, operator: str, expected_value: Any, field_exists: bool
    ) -> bool:
        """Apply a specific operator comparison using pattern matching.

        Uses Python 3.10+ match/case with guard clauses for clean, readable code.

        Args:
            actual_value: The actual value from metadata
            operator: Operator to apply (eq, ne, gt, etc.)
            expected_value: Value to compare against
            field_exists: Whether the field exists in metadata

        Returns:
            True if comparison succeeds, False otherwise
        """
        # Handle missing fields (field doesn't exist at all)
        if not field_exists:
            return False

        try:
            match operator:
                case FilterOperator.EQ:
                    return bool(actual_value == expected_value)

                case FilterOperator.NE:
                    return bool(actual_value != expected_value)

                case FilterOperator.GT:
                    return bool(actual_value > expected_value)

                case FilterOperator.GTE:
                    return bool(actual_value >= expected_value)

                case FilterOperator.LT:
                    return bool(actual_value < expected_value)

                case FilterOperator.LTE:
                    return bool(actual_value <= expected_value)

                case FilterOperator.IN if isinstance(expected_value, (list, tuple, set)):
                    return bool(actual_value in expected_value)

                case FilterOperator.CONTAINS if isinstance(actual_value, (list, tuple, set)):
                    return bool(expected_value in actual_value)

                case FilterOperator.SUBSTRING if isinstance(actual_value, str) and isinstance(
                    expected_value, str
                ):
                    return bool(expected_value.lower() in actual_value.lower())

                case _:
                    return False
        except TypeError:
            # Comparison operators (>, <, >=, <=, in) may fail on incompatible types
            return False

    def _evaluate_equality(
        self, actual_value: Any, expected_value: Any, field_exists: bool
    ) -> bool:
        """Evaluate simple equality condition (backward compatible).

        Args:
            actual_value: The actual value from metadata
            expected_value: Value to compare against
            field_exists: Whether the field exists in metadata

        Returns:
            True if values are equal, False otherwise
        """
        # If field doesn't exist in metadata, filter doesn't match
        if not field_exists:
            return False

        return bool(actual_value == expected_value)

    def _field_exists(self, data: dict[str, Any], key_path: str) -> bool:
        """Check if a field exists in metadata using dot notation.

        Args:
            data: Dictionary to search in
            key_path: Key path (e.g., "author.name" or "tags")

        Returns:
            True if field exists (even if value is None), False otherwise

        Example:
            >>> data = {"status": None, "author": {"name": "John"}}
            >>> _field_exists(data, "status")
            True
            >>> _field_exists(data, "missing")
            False
        """
        keys = key_path.split(".")
        value = data

        for key in keys:
            if isinstance(value, dict) and key in value:
                value = value[key]
            else:
                return False

        return True

    def _get_nested_value(self, data: dict[str, Any], key_path: str) -> Any:
        """Get a nested value from a dictionary using dot notation.

        Supports accessing nested dictionaries using dot-separated keys.

        Args:
            data: Dictionary to search in
            key_path: Key path (e.g., "author.name" or "tags")

        Returns:
            Value at the key path, or None if not found

        Example:
            >>> data = {"author": {"name": "John", "age": 30}}
            >>> _get_nested_value(data, "author.name")
            'John'
            >>> _get_nested_value(data, "author.email")
            None
        """
        keys = key_path.split(".")
        value = data

        for key in keys:
            if isinstance(value, dict) and key in value:
                value = value[key]
            else:
                return None

        return value


__all__ = ["FilterService", "FilterOperator"]
