# Pytest Isolation Report — VeriFact v1.2

## Fixes Applied
1. Registered the `live` marker in [pytest.ini](file:///c:/Users/Rohan/Desktop/mini-project/verifact/backend/pytest.ini):
   `live: marks tests that make external network/API calls (deselect with '-m "not live"')`
2. Decorated `test_14_live_tavily_australian_government_source_retrieval` in [test_web_evidence.py](file:///c:/Users/Rohan/Desktop/mini-project/verifact/backend/tests/test_web_evidence.py#L1419) with `@pytest.mark.live`.
3. Audited all other tests in `backend/tests/*.py` for `dotenv_values`, `TavilyClient(`, and `OpenRouterClient(`: all other tests use `MockTavilyClient` or mocked HTTP transports/dummy keys.

## Collection Verification (Zero Live Execution)
- `pytest -m "live" --collect-only -q`: collected `1/905` (`test_14_live_tavily_australian_government_source_retrieval`, `904 deselected`).
- `pytest -m "not live" --collect-only -q`: excluded `test_14_live_tavily_australian_government_source_retrieval`.
