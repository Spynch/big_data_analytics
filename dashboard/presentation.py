import pandas as pd
import streamlit as st

from mart_data import MartUnavailable, VerticaUnavailable


def read_mart(read, *args):
    try:
        return read(*args)
    except VerticaUnavailable:
        st.error("Не удалось подключиться к Vertica. Проверьте доступность базы и настройки подключения.")
    except MartUnavailable:
        st.error("Не удалось прочитать витрину. Проверьте её схему и права пользователя на чтение.")
    return None


def utc_stamp(value):
    if pd.isna(value):
        return "время неизвестно"
    return pd.to_datetime(value, utc=True).strftime("%d.%m.%Y %H:%M:%S UTC")


def show_table(rows, labels, *, time_columns=(), log_column=None):
    # Select the display columns before sending the dataframe to the browser.
    table = rows[list(labels)].copy()
    config = {}
    for column in time_columns:
        table[column] = pd.to_datetime(table[column], utc=True)
        config[column] = st.column_config.DatetimeColumn(
            labels[column], format="DD.MM.YYYY HH:mm:ss", timezone="UTC"
        )
    if "activity_date" in table:
        config["activity_date"] = st.column_config.DateColumn("Дата", format="DD.MM.YYYY")
    if log_column:
        config[log_column] = st.column_config.LinkColumn(
            labels[log_column], display_text="Открыть журнал"
        )
    table = table.rename(columns=labels)
    return st.dataframe(
        table,
        hide_index=True,
        width="stretch",
        column_config={labels[column]: settings for column, settings in config.items()},
    )
