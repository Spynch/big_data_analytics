import streamlit as st

from analytics_page import show_analytics
from monitoring_pages import show_executions, show_schedules


st.set_page_config(
    page_title="Хранилище социальной сети",
    page_icon=":material/monitoring:",
    layout="wide",
)

with st.sidebar:
    st.markdown("**Хранилище социальной сети**")

page = st.navigation(
    [
        st.Page(show_analytics, title="Аналитика", icon=":material/bar_chart:"),
        st.Page(
            show_schedules,
            title="Расписания",
            icon=":material/event_repeat:",
            url_path="schedules",
        ),
        st.Page(
            show_executions,
            title="Выполнения",
            icon=":material/playlist_play:",
            url_path="executions",
        ),
    ]
)
page.run()
