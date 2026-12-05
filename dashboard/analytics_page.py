import pandas as pd
import streamlit as st

from mart_data import analytics_range, analytics_rows
from presentation import read_mart, show_table, utc_stamp


DAY_COLUMNS = {
    "activity_date": "Дата",
    "message_count": "Сообщения",
    "group_count": "Активные группы",
    "sender_count": "Уникальные отправители",
    "participant_count": "Участники переписки",
}
GROUP_COLUMNS = {
    "activity_date": "Дата",
    "group": "Группа",
    "message_count": "Сообщения",
    "sender_count": "Уникальные отправители",
    "recipient_count": "Уникальные получатели",
    "participant_count": "Участники переписки",
}
PERSON_COLUMNS = {
    "activity_date": "Дата",
    "person": "Пользователь",
    "sent_count": "Отправлено",
    "received_count": "Получено",
    "group_count": "Активные группы",
}


def _entity_label(name, entity_id):
    if pd.notna(name) and str(name).strip():
        return f"{str(name).strip()} · ID {entity_id}"
    return f"ID {entity_id}"


def _groups_and_days(days, groups):
    options = {
        row.group_id: _entity_label(row.group_title, row.group_id)
        for row in groups[["group_id", "group_title"]].drop_duplicates("group_id").itertuples()
    }
    group_id = st.selectbox(
        "Группа",
        [None, *sorted(options, key=options.get)],
        format_func=lambda value: "Все группы" if value is None else options[value],
    )
    filtered_groups = groups if group_id is None else groups[groups["group_id"] == group_id]
    activity = days if group_id is None else filtered_groups
    if activity.empty:
        st.info("За выбранный период сообщений нет.")
        return

    messages, active_groups, active_days = st.columns(3)
    messages.metric("Сообщения", int(activity["message_count"].sum()))
    active_groups.metric("Активные группы", filtered_groups["group_id"].nunique())
    active_days.metric("Дни с сообщениями", activity["activity_date"].nunique())

    st.subheader("Сообщения по дням")
    st.bar_chart(
        activity[["activity_date", "message_count"]].rename(columns=DAY_COLUMNS),
        x="Дата",
        y="Сообщения",
        x_label="Дата сообщения",
        color="#3468cf",
        height=280,
    )
    if group_id is None:
        with st.expander("Дневные показатели"):
            show_table(days, DAY_COLUMNS)

    st.subheader("Активность групп")
    if filtered_groups.empty:
        st.info("За выбранный период групп с сообщениями нет.")
        return
    group_table = filtered_groups.assign(group=filtered_groups["group_id"].map(options))
    show_table(group_table, GROUP_COLUMNS)


def _people(people):
    if people.empty:
        st.info("За выбранный период активности пользователей нет.")
        return

    people = people.assign(
        person=[
            _entity_label(name, person_id)
            for name, person_id in zip(people["person_name"], people["person_id"])
        ]
    )
    totals = people.groupby("person")[["sent_count", "received_count"]].sum()
    top_people = (
        totals.assign(activity=totals.sum(axis=1))
        .nlargest(10, "activity")
        .drop(columns="activity")
        .reset_index()
    )
    st.subheader("Отправленные и полученные сообщения")
    st.bar_chart(
        top_people.rename(columns=PERSON_COLUMNS),
        x="Пользователь",
        y=["Отправлено", "Получено"],
        x_label="10 самых активных пользователей",
        y_label="Сообщения",
        color=["#3468cf", "#168677"],
        stack=False,
        horizontal=True,
        height=320,
    )
    st.subheader("Активность пользователей по дням")
    st.caption("Показатели по всем группам за выбранный период.")
    show_table(people, PERSON_COLUMNS)


@st.fragment(run_every="60s")
def _analytics():
    bounds = read_mart(analytics_range)
    if bounds is None:
        return
    first, last = bounds
    if first is None:
        st.caption("Время обновления витрин пока неизвестно.")
        st.info("Аналитические витрины пока пусты.")
        return

    period = st.date_input(
        "Период сообщений", value=(first, last), min_value=first, max_value=last, format="DD.MM.YYYY"
    )
    if len(period) != 2:
        st.info("Укажите начало и конец периода.")
        return

    result = read_mart(analytics_rows, *period)
    if result is None:
        return
    days, groups, people, refreshed_at = result
    st.caption(f"Обновление аналитических витрин · {utc_stamp(refreshed_at)}")

    daily_tab, people_tab = st.tabs(["Дни и группы", "Люди"])
    with daily_tab:
        _groups_and_days(days, groups)
    with people_tab:
        _people(people)


def show_analytics():
    st.title("Аналитика сообщений")
    _analytics()
