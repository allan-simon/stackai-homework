"""Unit tests for FilterService.

Tests all filter operators and edge cases.
"""

import pytest

from vectordb.services.filter_service import FilterOperator, FilterService


class TestFilterService:
    """Unit tests for FilterService."""

    @pytest.fixture
    def filter_service(self):
        """Create a filter service instance."""
        return FilterService()

    def test_equality_operator_explicit(self, filter_service):
        """Test explicit equality operator."""
        metadata = {"status": "active", "count": 42}
        filters = {"status": {"eq": "active"}}

        assert filter_service.matches_filters(metadata, filters) is True

        filters = {"status": {"eq": "inactive"}}
        assert filter_service.matches_filters(metadata, filters) is False

    def test_equality_operator_implicit(self, filter_service):
        """Test implicit equality (backward compatible)."""
        metadata = {"status": "active", "count": 42}
        filters = {"status": "active", "count": 42}

        assert filter_service.matches_filters(metadata, filters) is True

        filters = {"status": "inactive"}
        assert filter_service.matches_filters(metadata, filters) is False

    def test_not_equal_operator(self, filter_service):
        """Test not equal operator."""
        metadata = {"status": "active", "archived": False}
        filters = {"status": {"ne": "archived"}}

        assert filter_service.matches_filters(metadata, filters) is True

        filters = {"status": {"ne": "active"}}
        assert filter_service.matches_filters(metadata, filters) is False

    def test_greater_than_operator(self, filter_service):
        """Test greater than operator."""
        metadata = {"year": 2024, "score": 0.95}

        # Integer comparison
        filters = {"year": {"gt": 2023}}
        assert filter_service.matches_filters(metadata, filters) is True

        filters = {"year": {"gt": 2024}}
        assert filter_service.matches_filters(metadata, filters) is False

        # Float comparison
        filters = {"score": {"gt": 0.9}}
        assert filter_service.matches_filters(metadata, filters) is True

    def test_greater_than_or_equal_operator(self, filter_service):
        """Test greater than or equal operator."""
        metadata = {"year": 2024, "score": 0.95}

        filters = {"year": {"gte": 2023}}
        assert filter_service.matches_filters(metadata, filters) is True

        filters = {"year": {"gte": 2024}}
        assert filter_service.matches_filters(metadata, filters) is True

        filters = {"year": {"gte": 2025}}
        assert filter_service.matches_filters(metadata, filters) is False

    def test_less_than_operator(self, filter_service):
        """Test less than operator."""
        metadata = {"year": 2024, "priority": 3}

        filters = {"year": {"lt": 2025}}
        assert filter_service.matches_filters(metadata, filters) is True

        filters = {"year": {"lt": 2024}}
        assert filter_service.matches_filters(metadata, filters) is False

    def test_less_than_or_equal_operator(self, filter_service):
        """Test less than or equal operator."""
        metadata = {"year": 2024, "priority": 3}

        filters = {"year": {"lte": 2025}}
        assert filter_service.matches_filters(metadata, filters) is True

        filters = {"year": {"lte": 2024}}
        assert filter_service.matches_filters(metadata, filters) is True

        filters = {"year": {"lte": 2023}}
        assert filter_service.matches_filters(metadata, filters) is False

    def test_in_operator_with_list(self, filter_service):
        """Test in operator with list of values."""
        metadata = {"status": "active", "category": "python"}

        # Value in list
        filters = {"status": {"in": ["active", "pending", "draft"]}}
        assert filter_service.matches_filters(metadata, filters) is True

        # Value not in list
        filters = {"status": {"in": ["archived", "deleted"]}}
        assert filter_service.matches_filters(metadata, filters) is False

    def test_in_operator_with_tuple(self, filter_service):
        """Test in operator with tuple of values."""
        metadata = {"priority": 1}

        filters = {"priority": {"in": (1, 2, 3)}}
        assert filter_service.matches_filters(metadata, filters) is True

    def test_contains_operator(self, filter_service):
        """Test contains operator for array fields."""
        metadata = {"tags": ["python", "fastapi", "api"], "categories": ["tech"]}

        # Contains value
        filters = {"tags": {"contains": "python"}}
        assert filter_service.matches_filters(metadata, filters) is True

        # Doesn't contain value
        filters = {"tags": {"contains": "java"}}
        assert filter_service.matches_filters(metadata, filters) is False

        # Multiple contains checks
        filters = {"tags": {"contains": "fastapi"}, "categories": {"contains": "tech"}}
        assert filter_service.matches_filters(metadata, filters) is True

    def test_substring_operator(self, filter_service):
        """Test substring operator for string fields (case-insensitive)."""
        metadata = {
            "filename": "/path/to/my_file.py",
            "title": "Python Tutorial",
            "extension": ".txt",
        }

        # Substring match (case-insensitive)
        filters = {"filename": {"substring": ".py"}}
        assert filter_service.matches_filters(metadata, filters) is True

        # Substring match (case-insensitive, different case)
        filters = {"filename": {"substring": "MY_FILE"}}
        assert filter_service.matches_filters(metadata, filters) is True

        # Substring match at beginning
        filters = {"filename": {"substring": "/path"}}
        assert filter_service.matches_filters(metadata, filters) is True

        # No substring match
        filters = {"filename": {"substring": ".js"}}
        assert filter_service.matches_filters(metadata, filters) is False

        # Substring on title
        filters = {"title": {"substring": "python"}}
        assert filter_service.matches_filters(metadata, filters) is True

        # Substring on extension
        filters = {"extension": {"substring": "txt"}}
        assert filter_service.matches_filters(metadata, filters) is True

        # Multiple substring checks
        filters = {"filename": {"substring": ".py"}, "title": {"substring": "tutorial"}}
        assert filter_service.matches_filters(metadata, filters) is True

    def test_nested_metadata_dot_notation(self, filter_service):
        """Test nested metadata access with dot notation."""
        metadata = {
            "author": {"name": "John Doe", "age": 30, "contact": {"email": "john@example.com"}},
            "year": 2024,
        }

        # Single level nesting
        filters = {"author.name": "John Doe"}
        assert filter_service.matches_filters(metadata, filters) is True

        # Multi-level nesting
        filters = {"author.contact.email": "john@example.com"}
        assert filter_service.matches_filters(metadata, filters) is True

        # Nested with operator
        filters = {"author.age": {"gte": 25}}
        assert filter_service.matches_filters(metadata, filters) is True

    def test_multiple_filters_all_must_match(self, filter_service):
        """Test that all filters must match (AND logic)."""
        metadata = {"status": "active", "year": 2024, "tags": ["python", "api"], "score": 0.95}

        # All filters match
        filters = {
            "status": "active",
            "year": {"gte": 2023},
            "tags": {"contains": "python"},
            "score": {"gt": 0.9},
        }
        assert filter_service.matches_filters(metadata, filters) is True

        # One filter doesn't match
        filters = {"status": "active", "year": {"gte": 2025}}  # This fails
        assert filter_service.matches_filters(metadata, filters) is False

    def test_missing_field_returns_false(self, filter_service):
        """Test that filtering on missing field returns False."""
        metadata = {"status": "active"}

        filters = {"nonexistent_field": "value"}
        assert filter_service.matches_filters(metadata, filters) is False

        filters = {"nonexistent_field": {"gt": 10}}
        assert filter_service.matches_filters(metadata, filters) is False

    def test_empty_filters_returns_true(self, filter_service):
        """Test that empty filters match everything."""
        metadata = {"status": "active", "year": 2024}
        filters = {}

        assert filter_service.matches_filters(metadata, filters) is True

    def test_string_comparison_operators(self, filter_service):
        """Test comparison operators with strings."""
        metadata = {"title": "Python Tutorial", "category": "B"}

        # String comparison (lexicographic)
        filters = {"category": {"gt": "A"}}
        assert filter_service.matches_filters(metadata, filters) is True

        filters = {"category": {"lt": "C"}}
        assert filter_service.matches_filters(metadata, filters) is True

    def test_date_string_comparison(self, filter_service):
        """Test comparison with date strings (ISO format)."""
        metadata = {"created_at": "2024-06-15", "updated_at": "2024-12-13"}

        # Date string comparisons work lexicographically
        filters = {"created_at": {"gte": "2024-01-01"}}
        assert filter_service.matches_filters(metadata, filters) is True

        filters = {"created_at": {"lt": "2025-01-01"}}
        assert filter_service.matches_filters(metadata, filters) is True

    def test_contains_operator_with_non_list_returns_false(self, filter_service):
        """Test that contains operator on non-list field returns False."""
        metadata = {"status": "active"}  # Not a list

        filters = {"status": {"contains": "active"}}
        assert filter_service.matches_filters(metadata, filters) is False

    def test_in_operator_with_non_list_expected_returns_false(self, filter_service):
        """Test that in operator with non-list expected value returns False."""
        metadata = {"status": "active"}

        # Expected value should be a list, but it's a string
        filters = {"status": {"in": "active"}}
        assert filter_service.matches_filters(metadata, filters) is False

    def test_mixed_operator_and_equality_filters(self, filter_service):
        """Test mixing operator-based and equality-based filters."""
        metadata = {"status": "active", "year": 2024, "author": "John Doe", "score": 0.95}

        filters = {
            "status": "active",  # Equality
            "year": {"gte": 2023},  # Operator
            "author": "John Doe",  # Equality
            "score": {"gt": 0.9},  # Operator
        }

        assert filter_service.matches_filters(metadata, filters) is True

    def test_comparison_with_incompatible_types(self, filter_service):
        """Test that comparison with incompatible types returns False."""
        metadata = {"status": "active"}  # String

        # Trying to compare string with number
        filters = {"status": {"gt": 100}}
        assert filter_service.matches_filters(metadata, filters) is False

    def test_nested_missing_field(self, filter_service):
        """Test filtering on nested missing field."""
        metadata = {"author": {"name": "John"}}

        # Missing nested field
        filters = {"author.email": "john@example.com"}
        assert filter_service.matches_filters(metadata, filters) is False

        # Missing parent field
        filters = {"contact.email": "john@example.com"}
        assert filter_service.matches_filters(metadata, filters) is False

    def test_complex_real_world_example(self, filter_service):
        """Test a complex real-world filtering scenario."""
        metadata = {
            "title": "Introduction to FastAPI",
            "author": {"name": "John Doe", "verified": True},
            "tags": ["python", "fastapi", "web", "api"],
            "year": 2024,
            "rating": 4.8,
            "views": 15420,
            "status": "published",
        }

        # Complex filter: published articles from 2023+, high rating, contains python tag
        filters = {
            "status": "published",
            "year": {"gte": 2023},
            "rating": {"gt": 4.5},
            "tags": {"contains": "python"},
            "views": {"gt": 10000},
            "author.verified": True,
        }

        assert filter_service.matches_filters(metadata, filters) is True

        # Change one condition to fail
        filters["rating"] = {"gt": 4.9}
        assert filter_service.matches_filters(metadata, filters) is False

    def test_boolean_filters(self, filter_service):
        """Test filtering on boolean values."""
        metadata = {"published": True, "archived": False}

        filters = {"published": True}
        assert filter_service.matches_filters(metadata, filters) is True

        filters = {"published": {"eq": True}}
        assert filter_service.matches_filters(metadata, filters) is True

        filters = {"archived": {"ne": True}}
        assert filter_service.matches_filters(metadata, filters) is True

    def test_none_values(self, filter_service):
        """Test filtering with None values."""
        metadata = {"status": None, "count": 42}

        # None equality
        filters = {"status": None}
        assert filter_service.matches_filters(metadata, filters) is True

        # None with operator returns False (missing field)
        filters = {"status": {"gt": 0}}
        assert filter_service.matches_filters(metadata, filters) is False


class TestFilterOperator:
    """Test FilterOperator constants."""

    def test_all_operators_defined(self):
        """Test that all operators are defined."""
        assert FilterOperator.EQ == "eq"
        assert FilterOperator.NE == "ne"
        assert FilterOperator.GT == "gt"
        assert FilterOperator.GTE == "gte"
        assert FilterOperator.LT == "lt"
        assert FilterOperator.LTE == "lte"
        assert FilterOperator.IN == "in"
        assert FilterOperator.CONTAINS == "contains"
        assert FilterOperator.SUBSTRING == "substring"

    def test_all_operators_set(self):
        """Test that ALL_OPERATORS contains all operators."""
        expected = {"eq", "ne", "gt", "gte", "lt", "lte", "in", "contains", "substring"}
        assert FilterOperator.ALL_OPERATORS == expected
