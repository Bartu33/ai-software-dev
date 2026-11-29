"""Streamlit app of ai-software-dev (design §10.2): the entry point with the page menu.

    streamlit run app/main.py            # from the project folder

Pages: Run (`app/run.py`: request, spec approval, live graph, workspace tabs) and History
(`app/history.py`: past runs). Both only draw; the logic is in `devteam.ui`.
"""

from __future__ import annotations

import streamlit as st

# Keeps lines readable on wide screens; the theme itself is in .streamlit/config.toml.
STYLE = """<style>
[data-testid="stMainBlockContainer"] { max-width: 1500px; padding-top: 2rem; }
.dt-strip { display: flex; flex-wrap: wrap; gap: 0.6rem 3rem; align-items: flex-start; }
.dt-metrics { display: flex; flex-wrap: wrap; gap: 0.6rem 2.2rem; }
.dt-label, .dt-note { font-size: 0.8rem; opacity: 0.7; }
.dt-value { font-size: 1.6rem; line-height: 1.2; white-space: nowrap; }
.dt-models { font-size: 0.9rem; line-height: 1.5; overflow-wrap: anywhere; }
.dt-role { opacity: 0.7; }
</style>"""

RUN_PAGE = "run.py"
HISTORY_PAGE = "history.py"


def main() -> None:
    st.set_page_config(page_title="ai-software-dev", layout="wide")
    st.markdown(STYLE, unsafe_allow_html=True)
    pages = [
        st.Page(RUN_PAGE, title="Run", icon=":material/play_circle:", default=True),
        st.Page(HISTORY_PAGE, title="History", icon=":material/history:",
                url_path="history"),
    ]
    st.navigation(pages).run()


main()
