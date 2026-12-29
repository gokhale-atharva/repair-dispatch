"""Run a successful mock trace and a deliberately failed extraction trace."""
import argparse
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from uuid import uuid4

from dotenv import load_dotenv
from langchain_core.runnables import RunnableLambda
from langsmith import Client, tracing_context
from langsmith.utils import LangSmithNotFoundError

from dispatch.domain import tomorrow
from dispatch.intelligence import key_available
from dispatch.scenarios import DEMO
from dispatch.store import Store
from dispatch.workflow import build_workflow, run_call


def fail_extraction(_reply):
    raise TimeoutError("Simulated extraction timeout for the failed LangSmith trace")


def run_pair(use_model):
    date = tomorrow()
    success, failure = uuid4(), uuid4()
    with TemporaryDirectory(prefix="repair-dispatch-traces-") as directory:
        store = Store(local_dir=directory)
        store.seed(date)
        graph = build_workflow(store, use_model=use_model, strict_errors=True)
        result = run_call(graph, f"{date}-V09", "1", DEMO[0].reply, run_id=success)
        if result["outcome"] != "confirmed":
            raise RuntimeError(f"Expected a confirmed mock visit, got {result['outcome']}.")
        print(f"Success run: {success} ({result['outcome']})")
        try:
            graph = build_workflow(store, extractor=RunnableLambda(fail_extraction), strict_errors=True)
            run_call(graph, f"{date}-V03", "1", "Mock refrigerator reply", run_id=failure)
        except TimeoutError:
            print(f"Failed run:  {failure} (simulated extraction timeout)")
    return success, failure


def read_uploaded(client, run_id):
    deadline = monotonic() + 20
    while True:
        try:
            run = client.read_run(run_id)
            if run.end_time:
                return run
        except LangSmithNotFoundError:
            pass
        if monotonic() >= deadline:
            raise RuntimeError(f"LangSmith did not return the completed run {run_id}.")
        sleep(1)


def main():
    load_dotenv(Path(__file__).with_name(".env"))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--share", action="store_true", help="Publish links to these two mock runs.")
    parser.add_argument("--live-model", action="store_true", help="Use Gemini in the successful run.")
    options = parser.parse_args()
    configured = bool(os.getenv("LANGSMITH_API_KEY") or os.getenv("LANGCHAIN_API_KEY"))
    if options.share and not configured:
        parser.error("Set LANGSMITH_API_KEY in the project's ignored .env file before using --share.")
    if options.live_model and not key_available():
        parser.error("Set GEMINI_API_KEY or GOOGLE_API_KEY before using --live-model.")

    tracing = configured and (options.share or os.getenv("LANGSMITH_TRACING", "").lower() == "true")
    client = Client() if tracing else None
    project = os.getenv("LANGSMITH_PROJECT", "repair-dispatch")
    with tracing_context(enabled=tracing, client=client, project_name=project):
        success, failure = run_pair(options.live_model)
    if client:
        client.flush()
        if options.share:
            good, bad = read_uploaded(client, success), read_uploaded(client, failure)
            if good.error or not bad.error:
                raise RuntimeError("LangSmith did not report the expected success and failure states.")
            print(f"Successful trace: {client.share_run(success)}")
            print(f"Failed trace:     {client.share_run(failure)}")
        else:
            print(f"Find the two runs above in the {project} LangSmith project.")
    else:
        print("LangSmith upload disabled. Set LANGSMITH_TRACING and LANGSMITH_API_KEY to capture shareable traces.")


if __name__ == "__main__":
    main()
