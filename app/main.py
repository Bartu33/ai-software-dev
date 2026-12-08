"""Streamlit app of ai-software-dev (design §10.2): the entry point with the page menu.

    streamlit run app/main.py            # from the project folder

Pages: Run (`app/run.py`: request, spec approval, live graph, workspace tabs) and History
(`app/history.py`: past runs). Both only draw; the logic is in `devteam.ui`.
"""

from __future__ import annotations

from pathlib import Path

import streamlit as st

from devteam.ui import theme

# Token variables and the `dt-` rules (devteam.ui.theme) of the main theme; the Streamlit
# theme itself is in .streamlit/config.toml.
STYLE = theme.css()

LOGO = Path(__file__).resolve().parent / "assets" / "logo"
RUN_PAGE = "run.py"
HISTORY_PAGE = "history.py"


def main() -> None:
    icon = LOGO / "logo_blue.png"
    st.set_page_config(page_title="ai-software-dev", layout="wide",
                       page_icon=str(icon) if icon.is_file() else None)
    palette = theme.palette_for(st.get_option("theme.base"))  # the theme in config.toml
    st.markdown(theme.css(palette), unsafe_allow_html=True)
    if (logo := LOGO / palette.logo).is_file():  # a missing file is no error (§6.4)
        st.logo(str(logo), size="large")
    pages = [
        st.Page(RUN_PAGE, title="Run", icon=":material/play_circle:", default=True),
        st.Page(HISTORY_PAGE, title="History", icon=":material/history:",
                url_path="history"),
    ]
    st.navigation(pages).run()


main()
