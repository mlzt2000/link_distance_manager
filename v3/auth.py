"""
Authentication and user management for Bus Network Manager.
Uses the bcrypt package directly for password hashing. Works with both SQLite and Snowflake
via the shared session interface from db_backend.
"""
from __future__ import annotations

try:
    import bcrypt as _bcrypt
except ImportError:
    _bcrypt = None  # type: ignore

VALID_ROLES = ("viewer", "editor", "manager", "admin")


def hash_password(plain_password: str) -> str:
    """Hash a password for storage. Requires the bcrypt package."""
    if _bcrypt is None:
        raise RuntimeError("bcrypt is required for password hashing. Install with: pip install bcrypt")
    return _bcrypt.hashpw(plain_password.encode("utf-8"), _bcrypt.gensalt(rounds=12)).decode("utf-8")


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plain password against a stored hash."""
    if _bcrypt is None:
        return False
    try:
        return _bcrypt.checkpw(plain_password.encode("utf-8"), password_hash.encode("utf-8"))
    except Exception:
        return False


def _table(schema_path: str) -> str:
    """Return qualified table name for APP_USERS."""
    prefix = f"{schema_path}." if schema_path else ""
    return f"{prefix}APP_USERS"


def _esc(s: str) -> str:
    return (s or "").replace("'", "''")


def get_user_by_username(session, username: str) -> dict | None:
    """Return user row (username, password_hash, role, is_active, created_at, created_by) or None."""
    from db_backend import SCHEMA_PATH
    table = _table(SCHEMA_PATH)
    q = f"SELECT USERNAME, PASSWORD_HASH, ROLE, COALESCE(IS_ACTIVE, 1) AS IS_ACTIVE, CREATED_AT, CREATED_BY FROM {table} WHERE USERNAME = '{_esc(username)}'"
    rows = session.sql(q).collect()
    if not rows:
        return None
    r = rows[0]
    return {
        "username": r.get("USERNAME"),
        "password_hash": r.get("PASSWORD_HASH"),
        "role": r.get("ROLE"),
        "is_active": int(r.get("IS_ACTIVE", 1)) if r.get("IS_ACTIVE") is not None else 1,
        "created_at": r.get("CREATED_AT"),
        "created_by": r.get("CREATED_BY"),
    }


def authenticate(session, username: str, password: str) -> dict | None:
    """
    Verify username/password and return user info (username, role) for session, or None.
    Excludes password_hash and respects is_active.
    """
    user = get_user_by_username(session, username)
    if not user or not user.get("is_active"):
        return None
    if not verify_password(password, user["password_hash"] or ""):
        return None
    return {"username": user["username"], "role": user["role"]}


def list_users(session) -> list[dict]:
    """Return list of users for admin (username, role, created_at, created_by, is_active). No password."""
    from db_backend import SCHEMA_PATH
    table = _table(SCHEMA_PATH)
    q = f"SELECT USERNAME, ROLE, CREATED_AT, CREATED_BY, COALESCE(IS_ACTIVE, 1) AS IS_ACTIVE FROM {table} ORDER BY USERNAME"
    rows = session.sql(q).collect()
    return [
        {
            "username": r.get("USERNAME"),
            "role": r.get("ROLE"),
            "created_at": r.get("CREATED_AT"),
            "created_by": r.get("CREATED_BY"),
            "is_active": int(r.get("IS_ACTIVE", 1)) if r.get("IS_ACTIVE") is not None else 1,
        }
        for r in rows
    ]


def create_user(session, username: str, password: str, role: str, created_by: str | None = None) -> str | None:
    """
    Create a new user. Returns None on success, or an error message string.
    """
    if role not in VALID_ROLES:
        return f"Invalid role: {role}"
    username = (username or "").strip()
    if not username:
        return "Username is required"
    if get_user_by_username(session, username) is not None:
        return "Username already exists"
    pwd_hash = hash_password(password)
    from db_backend import SCHEMA_PATH
    table = _table(SCHEMA_PATH)
    created_by_sql = f"'{_esc(created_by)}'" if created_by else "NULL"
    q = f"INSERT INTO {table} (USERNAME, PASSWORD_HASH, ROLE, CREATED_BY) VALUES ('{_esc(username)}', '{_esc(pwd_hash)}', '{role}', {created_by_sql})"
    try:
        session.sql(q).collect()
    except Exception as e:
        return str(e)
    return None


def update_user_role(session, username: str, new_role: str) -> str | None:
    """Update a user's role. Returns None on success, or an error message."""
    if new_role not in VALID_ROLES:
        return f"Invalid role: {new_role}"
    from db_backend import SCHEMA_PATH
    table = _table(SCHEMA_PATH)
    q = f"UPDATE {table} SET ROLE = '{new_role}' WHERE USERNAME = '{_esc(username)}'"
    try:
        session.sql(q).collect()
    except Exception as e:
        return str(e)
    return None


def set_password(session, username: str, new_password: str) -> str | None:
    """Set a new password for a user. Returns None on success, or an error message."""
    from db_backend import SCHEMA_PATH
    table = _table(SCHEMA_PATH)
    pwd_hash = hash_password(new_password)
    q = f"UPDATE {table} SET PASSWORD_HASH = '{_esc(pwd_hash)}' WHERE USERNAME = '{_esc(username)}'"
    try:
        session.sql(q).collect()
    except Exception as e:
        return str(e)
    return None
