# Test Isolation Audit — `pytest -m "not live"`

## 1. Root Cause of Live Test Execution
During the v1.2 offline regression run (`pytest -m "not live" -q`), `tests/test_web_evidence.py::test_14_live_tavily_australian_government_source_retrieval` executed and failed with `WebSearchError: Tavily returned HTTP 432`.

Inspection of `backend/pytest.ini` and `backend/tests/` confirms:
1. `backend/pytest.ini` contains only `asyncio_mode = auto`, `pythonpath = .`, and `testpaths = tests` — **no `markers` section is configured**.
2. `tests/test_web_evidence.py` line 1419 (`test_14_live_tavily_australian_government_source_retrieval`) has **no `@pytest.mark.live` decorator**.
3. No other test in `backend/tests/*.py` carries `@pytest.mark.live`.

Because the test is unmarked, `pytest -m "not live"` treats it as an offline test and executes it whenever `TAVILY_API_KEY` is present in `backend/.env`.

---

## 2. Safe Correction Proposal (Not Applied During Audit)
1. Register the `live` marker in `backend/pytest.ini`:
   ```ini
   markers =
       live: marks tests that make external network/API calls (deselect with '-m "not live"')
   ```
2. Decorate `test_14_live_tavily_australian_government_source_retrieval` (and any other live network tests) with `@pytest.mark.live`.
3. Verify offline isolation by running `pytest -m "not live" -q` and confirming `test_14_live_tavily_australian_government_source_retrieval` is deselected rather than executed.
