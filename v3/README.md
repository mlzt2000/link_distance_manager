# Bus Network Manager (v2)

Streamlit app for managing bus network data. It can run in **Streamlit in Snowflake** (Snowflake database) or **locally** with **SQLite**.

## Switching between SQLite and Snowflake

- **Snowflake** (default when not set): run inside Streamlit in Snowflake; uses `get_active_session()` and schema `PLAP.PLAP_TWM_USERSPACE_BIS`.
- **SQLite** (local): set environment variable **`USE_SQLITE=1`** (or `true` / `yes`). The app will use a local SQLite file and create tables on startup if needed.

Optional for SQLite:

- **`SQLITE_DB_PATH`**: path to the SQLite database file (default: `bus_network_v2.db` in the current directory).

## Dependencies

Install with: `pip install -r requirements.txt` (from the **v3** directory). Required: `streamlit`, `pandas`, `bcrypt` for password hashing and login.

## Run locally with SQLite

1. From the **v3** directory (or project root with `v3` on `PYTHONPATH`):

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
   cd v3
   python db_init_sqlite.py
   ```

   If you don’t run this, the app will call `init_database()` on startup when `USE_SQLITE=1`.

## Run in Streamlit in Snowflake

Do **not** set `USE_SQLITE`. Deploy and run the app in your Snowflake Streamlit environment as usual; it will use the active Snowflake session and the configured schema.

## Schema

Table definitions are in **`database_schema.txt`**. SQLite tables are created by **`db_init_sqlite.py`** and match that schema (names and columns); types are mapped to SQLite (e.g. INTEGER, REAL, TEXT).

## Accounts and roles

The app uses role-based access:

- **viewer**: Network Explorer only (read-only).
- **editor**: Network Explorer + Network Editor (stage changes; cannot commit).
- **manager**: Explorer + Editor + Commit Changes.
- **admin**: All of the above + Admin mode (user management and direct DB editing).

On first run with SQLite, if the **APP_USERS** table is empty, a default admin account is created:

- **Username:** `admin`
- **Password:** `admin123`

Change this password after first login (Admin → User management → Edit user → Reset password).

For **Snowflake** deployments, create the **APP_USERS** table in the same schema (e.g. `PLAP.PLAP_TWM_USERSPACE_BIS`) with columns: `USERNAME`, `PASSWORD_HASH`, `ROLE`, `CREATED_AT`, `CREATED_BY`, `IS_ACTIVE`, and seed at least one admin user (password hashed with the `bcrypt` package).
