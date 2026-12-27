"""For all tests."""
import pytest

from hydrosim.model.base import ValidationError, ValidationWarning
from tests.helpers import words_of_a_programmer


@pytest.fixture(autouse=True)
def plain_words(monkeypatch):
    """All that the model check says in any test can be read by someone who does not know the program."""
    said = []

    def remembering(make):
        def init(self, *args, **kwargs):
            make(self, *args, **kwargs)
            said.append(self)
        return init

    for kind in (ValidationError, ValidationWarning):
        monkeypatch.setattr(kind, "__init__", remembering(kind.__init__))
    yield
    for found in said:
        assert words_of_a_programmer(f"{found.message} {found.suggestion}") == [], found
