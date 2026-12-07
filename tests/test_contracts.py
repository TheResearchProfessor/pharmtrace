import pytest
from pydantic import ValidationError

from pharmtrace.contracts import NameLookupInput, SearchInput


def test_search_input_defaults_and_bounds():
    assert SearchInput(query="osteoarthritis").limit == 10
    with pytest.raises(ValidationError):
        SearchInput(query="test", limit=101)


def test_blank_name_rejected():
    with pytest.raises(ValidationError):
        NameLookupInput(name="   ")
