from uuid import uuid4

from langgraph.graph import END, START, StateGraph

from dispatch.domain import MENU, CallState
from dispatch.intelligence import OPT_OUT, QUESTION, build_extractor, extract_local, retriever

ASK = "What is the appliance problem, what landmark is nearby, and which listed time window works?"
KEY_REPLIES = {
    "1": "Thanks. I’ll check your visit details.",
    "2": "I’ll cancel the visit and release the slot.",
    "3": "I’ll help find a different time.",
}


def build_workflow(store, *, use_model=False, extractor=None, strict_errors=False):
    extractor = extractor or build_extractor(use_model)

    def call(state):
        if store.opted_out(state["visit_id"]):
            return {"request": "suppressed", "transcript": []}
        transcript = [{"speaker": "agent", "text": MENU}]
        key = state.get("key")
        if key is None:
            transcript.append({"speaker": "system", "text": "No answer"})
            return {"request": "unconfirmed", "transcript": transcript}
        transcript.append({"speaker": "customer", "text": f"Pressed {key}"})
        if key not in KEY_REPLIES:
            transcript.append({"speaker": "agent", "text": f"That key is invalid. {MENU}"})
            return {"request": "invalid_key", "transcript": transcript}
        transcript.append({"speaker": "agent", "text": KEY_REPLIES[key]})
        if key == "2" and not OPT_OUT.search(state.get("reply", "")):
            return {"request": "cancelled", "transcript": transcript}
        return {"request": "collect_details", "transcript": transcript}

    def detail(state):
        reply = state.get("reply", "").strip()
        transcript = [*state["transcript"], {"speaker": "agent", "text": ASK}]
        if reply:
            transcript.append({"speaker": "customer", "text": reply})
        local = extract_local(reply)
        try:
            details = extractor.invoke(reply) if reply else local
            source = "Gemini via LangChain" if use_model else "Offline parser"
            error = None
        except Exception:
            if strict_errors:
                raise
            details = local
            source = "Offline safety checks after model error"
            error = "The detail model failed. Dispatch must verify the customer's reply."
        faq = retriever.invoke(reply) if reply and QUESTION.search(reply) and not details.urgent and not details.do_not_call else None
        if faq:
            transcript.append({"speaker": "agent", "text": faq["answer"]})
        return {"transcript": transcript, "details": details.model_dump(), "source": source,
                "faq": faq, "human_reason": error}

    def decide(state):
        details = state.get("details") or {}
        faq = state.get("faq")
        key = state.get("key")
        request = state["request"]
        human = state.get("human_reason")
        transcript = list(state["transcript"])
        if request == "suppressed":
            reason = "Skipped because the customer has opted out of calls."
        elif request == "invalid_key":
            reason = "Logged the unsupported key and repeated the menu."
        elif request == "unconfirmed":
            reason = "The customer did not answer. The slot stays reserved pending follow-up."
        elif details.get("urgent"):
            request = "needs_human"
            reason = human = "Customer reported a possible appliance hazard. Dispatch review is urgent."
        elif details.get("do_not_call"):
            request = "cancelled" if key == "2" else "opted_out"
            reason = "Saved the do-not-call request and cancelled the visit." if key == "2" else "Saved the do-not-call request and preserved the existing visit."
        elif request == "cancelled":
            reason = "Customer explicitly cancelled the visit."
        elif human:
            request, reason = "needs_human", human
        elif faq and not faq["source"]:
            request = "needs_human"
            reason = human = "The FAQ and price list do not cover the customer's question."
        elif details.get("availability") == "unavailable" and not details.get("preferred_slot"):
            request = "needs_human"
            reason = human = "The customer reversed their confirmation and needs another time window."
            transcript.append({"speaker": "agent", "text": "Which listed window would work instead?"})
        elif details.get("availability") == "unclear" or (key == "3" and not details.get("preferred_slot")):
            request = "needs_human"
            reason = human = "The customer did not choose a clear time window."
            transcript.append({"speaker": "agent", "text": "Can you pick a specific listed window?"})
        elif not all(details.get(field) for field in ("problem", "landmark", "preferred_slot")):
            request = "needs_human"
            reason = human = "Dispatch needs to confirm missing appliance, landmark, or time details."
        elif key == "3" or details.get("availability") == "unavailable":
            request, reason = "rescheduled", "Customer requested a specific replacement window."
        else:
            request, reason = "confirmed", "Customer confirmed and supplied the visit details."
        return {"request": request, "human_reason": human, "transcript": transcript,
                "decisions": [{"action": request, "reason": reason}]}

    def handoff(state):
        # The audited call is the human queue entry. This node is visible in LangSmith.
        return {"human_reason": state["human_reason"]}

    graph = StateGraph(CallState)
    graph.add_node("calling_agent", call)
    graph.add_node("detail_agent", detail)
    graph.add_node("decision_agent", decide)
    graph.add_node("save_call_and_schedule", store.apply)
    graph.add_node("human_handoff", handoff)
    graph.add_edge(START, "calling_agent")
    graph.add_conditional_edges("calling_agent",
                                lambda state: "detail" if state["request"] == "collect_details" else "decide",
                                {"detail": "detail_agent", "decide": "decision_agent"})
    graph.add_edge("detail_agent", "decision_agent")
    graph.add_edge("decision_agent", "save_call_and_schedule")
    graph.add_conditional_edges("save_call_and_schedule",
                                lambda state: "human" if state.get("human_reason") else "end",
                                {"human": "human_handoff", "end": END})
    graph.add_edge("human_handoff", END)
    return graph.compile()


def run_call(graph, visit_id, key, reply="", *, run_id=None):
    run_id = run_id or uuid4()
    return graph.invoke(
        {"run_id": str(run_id), "visit_id": visit_id, "key": key, "reply": reply},
        config={"run_name": "repair_dispatch_call", "run_id": run_id, "tags": ["mock-data"]},
    )
