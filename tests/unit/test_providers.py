from unittest.mock import Mock

from ecom_agent.adapters.providers import Draft, collect, explain


def test_no_provider_or_timeout():
    assert collect(None, "US", "desk") == {"status": "offline", "records": []}
    adapter = Mock()
    adapter.collect.side_effect = TimeoutError
    assert collect(adapter, "US", "desk")["status"] == "timeout"
    assert explain(None, "why", {"source": "text"}) is None


def test_unverified_citation_is_hidden():
    model = Mock()
    model.draft.return_value = Draft("text", ("missing",))
    assert explain(model, "why", {"source": "text"}) is None
