"""History page of the Streamlit app (design §10.2): past runs, the same list as
`devteam history`. Opening a run switches to the Run page with `?run=<run_id>`."""

from __future__ import annotations

import os
from typing import Any

import streamlit as st

from devteam.settings import load_settings
from devteam.store import RunStore
from devteam.ui import history

RUN_PAGE = "run.py"


def main() -> None:
    settings = load_settings(os.environ.get("DEVTEAM_CONFIG", "config.yaml"))
    runs = RunStore(settings.output.runs_dir).list_runs()
    st.title("Run history")
    # a white card on the gray page, like the Run page (key -> class st-key-dt_card_*)
    with st.container(border=True, key="dt_card_history"):
        draw(runs)


def draw(runs: list[dict[str, Any]]) -> None:
    if not runs:
        st.info("No runs yet. Start one on the Run page.")
        return
    status = st.selectbox("Status", history.statuses(runs))
    rows = history.rows(runs, status)
    st.caption(f"{len(rows)} of {len(runs)} runs, newest first")
    st.dataframe([r.as_dict() for r in rows], hide_index=True, width="stretch",
                 column_config={"Tokens": st.column_config.NumberColumn(format="localized")})
    if not rows:
        return
    labels = {r.run_id: f"{r.run_id} · {r.status} · {r.request}" for r in rows}
    with st.form("open-run", border=False):
        chosen = st.selectbox("Open a run", list(labels), format_func=labels.__getitem__)
        if st.form_submit_button("Open", type="primary") and chosen:
            st.session_state["run_id"] = chosen  # the Run page reads the session first
            st.switch_page(RUN_PAGE, query_params={"run": chosen})


main()
