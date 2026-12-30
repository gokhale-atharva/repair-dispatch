# Mock run evidence

The two trace summaries below came from running `trace_demo.py` with the LangChain run collector. Each contains the workflow run and the extraction run captured during that attempt. The successful path uses offline mode and confirms a fictional visit. The failed path deliberately raises a timeout in the extractor.

- [Successful Hindi confirmation](success.json)
- [Failed extraction](failure.json)
- [MongoDB handoff document](mongodb-handoff.json)

The trace summaries are local evidence. For the assignment's shareable LangSmith links, configure `LANGSMITH_API_KEY` in the ignored `.env` and run `python trace_demo.py --share` from the repository. The script verifies the uploaded outcomes before printing both links.
