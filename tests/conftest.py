from datetime import date

import pytest

from intent_router import Router

TODAY = date(2026, 12, 16)  # a Wednesday


@pytest.fixture(scope="session")
def _shared_classifier():
    return Router.default(today=TODAY).classifier


@pytest.fixture
def router(_shared_classifier):
    """A fresh router (new sessions, audit log and approval queue) with a trained classifier."""
    return Router.default(today=TODAY, classifier=_shared_classifier)
