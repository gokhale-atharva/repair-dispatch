from pathlib import Path

import streamlit as st
from dotenv import load_dotenv
from pymongo.errors import PyMongoError

from dispatch.domain import SLOTS, tomorrow
from dispatch.intelligence import key_available
from dispatch.scenarios import DEMO
from dispatch.store import HUMAN_FILTER, SCHEDULE_SQL, Store
from dispatch.workflow import build_workflow, run_call

load_dotenv(Path(__file__).with_name(".env"))
st.set_page_config(page_title="Repair Dispatch", layout="wide")

st.html("""
<style>
[data-testid="stMainBlockContainer"] { max-width: 1280px; padding-top: 2.25rem; }
.dispatch-header {
  display: flex; gap: 1rem 2rem; justify-content: space-between; align-items: end; flex-wrap: wrap;
  background: #28372f; color: #faf6ed; border-radius: 18px; padding: clamp(20px, 4vw, 38px);
  margin-bottom: 1.25rem; border-bottom: 4px solid #712c46;
}
.dispatch-header h1 { color: inherit; padding: 0; margin: 0 0 .25rem; font-size: clamp(2rem, 5vw, 3rem); }
.dispatch-header p { margin: 0; color: #e5e9e0; }
.dispatch-date { font-variant-numeric: tabular-nums; font-weight: 650; }
.stButton button, .stFormSubmitButton button { min-height: 44px; transition: box-shadow 150ms, background-color 150ms; }
.stButton button:focus-visible, .stFormSubmitButton button:focus-visible { outline: 3px solid #712c46; outline-offset: 3px; }
.dispatch-metrics {
  display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: .75rem;
  margin: .25rem 0 1rem;
}
.dispatch-metrics div { background: #e5e9e0; border-radius: 10px; padding: .75rem 1rem; }
.dispatch-metrics dt { font-size: .875rem; line-height: 1.25; }
.dispatch-metrics dd { font-size: 1.7rem; font-weight: 650; margin: 0; font-variant-numeric: tabular-nums; }
@media (max-width: 640px) {
  .dispatch-metrics { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (prefers-reduced-motion: reduce) {
  .stButton button, .stFormSubmitButton button { transition: none; }
}
</style>
""")


@st.cache_resource
def get_store():
    return Store.from_env()


@st.cache_resource
def get_graph(_store, live):
    return build_workflow(_store, use_model=live)


def outcome_label(value):
    return value.replace("_", " ").capitalize()


def window_label(index):
    return SLOTS[index] if index is not None else "Any window"


date = tomorrow()
try:
    store = get_store()
    store.seed(date)
    audit_ready = store.flush()
    visits = store.visits(date)
    schedule = store.schedule(date)
    waitlist = store.waiting(date)
except Exception as exc:
    st.error(f"The dispatch database is unavailable ({type(exc).__name__}). Check the database services and reload.")
    st.stop()
try:
    records = store.audit.list(date)
    handoffs = store.audit.list(date, human_only=True)
except (OSError, PyMongoError):
    records, handoffs, audit_ready = [], [], False

st.html(f"""
<header class="dispatch-header">
  <div><h1>Repair Dispatch</h1><p>Simulate a repair confirmation and review the dispatch decision.</p></div>
  <p class="dispatch-date">Service date · {date}</p>
</header>
""")
st.caption(f"Mock customer data · {store.mode}")
if not audit_ready:
    st.warning("The audit store is unavailable. Saved schedule changes and pending call logs are safe in the dispatch database.")

metrics = {
    "Scheduled visits": len(schedule),
    "Confirmed or moved": sum(row["status"] in {"confirmed", "rescheduled"} for row in schedule),
    "Waiting for a slot": sum(row["promoted_visit_id"] is None for row in waitlist),
    "Human review": len(handoffs) if audit_ready else "Unavailable",
}
st.html('<dl class="dispatch-metrics">' + "".join(
    f"<div><dt>{name}</dt><dd>{value}</dd></div>" for name, value in metrics.items()) + "</dl>")

simulator, schedule_tab, queue, activity = st.tabs(["Call simulator", "Schedule", "Human review", "Call log"])

with simulator:
    controls, result_area = st.columns([1, 1.2], gap="large")
    with controls:
        st.subheader("Set up a call")
        preset = st.selectbox("Scenario", DEMO, format_func=lambda case: case.name)
        live = st.toggle("Use Gemini for detail extraction", value=False, disabled=not key_available(),
                         help="Uses the configured API key with the mock call text.")
        st.caption("Gemini is ready to try." if key_available() else "Offline parser available. Set a Gemini key to enable model extraction.")
        st.caption("Available windows: " + " · ".join(SLOTS))
        selected_id = f"{date}-V{preset.visit:02}"
        preferred = next((i for i, visit in enumerate(visits) if visit["id"] == selected_id), 0)
        keys = {"Confirm · 1": "1", "Cancel · 2": "2", "Reschedule · 3": "3", "Invalid key · 7": "7", "No answer": None}
        selected_key = list(keys.values()).index(preset.key)
        with st.form("simulate"):
            visit = st.selectbox("Visit", visits, index=preferred, key=f"visit-{preset.name}",
                                 format_func=lambda row: f"{row['name']} · {row['appliance']} ({outcome_label(row['status'])})")
            response = st.selectbox("Keypad response", list(keys), index=selected_key, key=f"key-{preset.name}")
            reply = st.text_area("Customer reply in Hindi or English", value=preset.reply, key=f"reply-{preset.name}",
                                 placeholder="Fridge is not cooling; near the clinic; 9 to 11")
            if st.form_submit_button("Run simulated call", type="primary", width="stretch"):
                with st.spinner("Running the call and checking the schedule…"):
                    try:
                        graph = get_graph(store, live)
                        st.session_state.last_call = run_call(graph, visit["id"], keys[response], reply)
                    except Exception as exc:
                        st.error(f"The call could not finish ({type(exc).__name__}). Check the database connection.")
                    else:
                        st.rerun()
    with result_area:
        st.subheader("Call outcome")
        result = st.session_state.get("last_call")
        if result:
            primary, *other = result["decisions"]
            if result["human_reason"]:
                st.warning(f"{outcome_label(result['outcome'])} · {primary['reason']}")
            else:
                st.info(f"{outcome_label(result['outcome'])} · {primary['reason']}")
            for decision in other:
                st.success(decision["reason"])
            st.caption(f"Extraction: {result['source']} · Run {result['run_id']}")
            if result["audit_pending"]:
                st.warning("The database saved this call. Its transcript is queued for the audit store.")
            if result["transcript"]:
                with st.container(border=True):
                    for turn in result["transcript"]:
                        st.caption(turn["speaker"].capitalize())
                        st.text(turn["text"])
            if result.get("details"):
                with st.expander("Extracted JSON"):
                    st.json(result["details"])
            if result.get("faq"):
                st.caption(f"FAQ source: {result['faq']['source'] or 'No matching entry'}")
        else:
            st.info("Run a scenario to see the transcript, decision and extracted details here.")

with schedule_tab:
    st.subheader("Tomorrow by technician")
    for technician in sorted({row["technician"] for row in schedule}):
        st.markdown(f"**{technician}**")
        rows = [{"Window": window_label(row["slot"]), "Customer": row["customer"],
                 "Appliance": row["appliance"], "Status": outcome_label(row["status"])}
                for row in schedule if row["technician"] == technician]
        st.dataframe(rows, hide_index=True, width="stretch")
    st.subheader("Waiting list")
    st.dataframe([{"Customer": row["name"], "Appliance": row["appliance"],
                   "Window": window_label(row["preferred_slot"]),
                   "Status": "Assigned" if row["promoted_visit_id"] else "Waiting"} for row in waitlist],
                 hide_index=True, width="stretch")
    with st.expander("SQL schema and schedule query"):
        st.code(SCHEDULE_SQL.replace("?", ":service_date").strip(), language="sql")
        st.code(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"), language="sql")

with queue:
    st.subheader("Cases for dispatch")
    names = {visit["id"]: visit["name"] for visit in visits}
    if handoffs:
        for doc in handoffs:
            with st.expander(f"{names.get(doc['visit_id'], doc['visit_id'])} · {doc['human_reason']}"):
                st.json(doc)
    elif audit_ready:
        st.info("No cases need human review yet.")
    with st.expander("MongoDB query"):
        st.code(f'db.calls.find({{"service_date":"{date}", "human_reason":{{"$type":"{HUMAN_FILTER["human_reason"]["$type"]}"}}}})', language="javascript")

with activity:
    st.subheader("Saved call documents")
    if records:
        for doc in records:
            with st.expander(f"{names.get(doc['visit_id'], doc['visit_id'])} · {outcome_label(doc['outcome'])}"):
                st.json(doc)
    elif audit_ready:
        st.info("Completed call attempts will appear here.")
