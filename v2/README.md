# Bus Network Manager (v2)

Streamlit app for managing bus network data. It can run in **Streamlit in Snowflake** (Snowflake database) or **locally** with **SQLite**.

## Switching between SQLite and Snowflake

- **Snowflake** (default when not set): run inside Streamlit in Snowflake; uses `get_active_session()` and schema `PLAP.PLAP_TWM_USERSPACE_BIS`.
- **SQLite** (local): set environment variable **`USE_SQLITE=1`** (or `true` / `yes`). The app will use a local SQLite file and create tables on startup if needed.

Optional for SQLite:

- **`SQLITE_DB_PATH`**: path to the SQLite database file (default: `bus_network_v2.db` in the current directory).

## Run locally with SQLite

1. From the **v2** directory (or project root with `v2` on `PYTHONPATH`):

   ```bash
   export USE_SQLITE=1
   streamlit run streamlit_app.py
   ```

   Or in one line:

   ```bash
   USE_SQLITE=1 streamlit run streamlit_app.py
   ```

2. (Optional) Create the database and tables manually before first run:

   ```bash
   cd v2
   python db_init_sqlite.py
   ```

   If you don’t run this, the app will call `init_database()` on startup when `USE_SQLITE=1`.

## Run in Streamlit in Snowflake

Do **not** set `USE_SQLITE`. Deploy and run the app in your Snowflake Streamlit environment as usual; it will use the active Snowflake session and the configured schema.

## Schema

Table definitions are in **`database_schema.txt`**. SQLite tables are created by **`db_init_sqlite.py`** and match that schema (names and columns); types are mapped to SQLite (e.g. INTEGER, REAL, TEXT).
