import os
import uuid
from supabase import create_client, Client
 
# ── Client setup ─────────────────────────────────────────────────────────────
 
SUPABASE_URL: str = os.environ.get("SUPABASE_URL", "")
SUPABASE_KEY: str = os.environ.get("SUPABASE_KEY", "")
 
_client: Client | None = None
 
 
def get_client() -> Client | None:
    global _client
    if not SUPABASE_URL or not SUPABASE_KEY:
        return None
    if _client is None:
        _client = create_client(SUPABASE_URL, SUPABASE_KEY)
    return _client
 
 
# ── Sessions ──────────────────────────────────────────────────────────────────
 
def create_session(user_id: str, title: str = "New Analysis") -> str | None:
    """
    Insert a new row into chat_sessions for the given user.
    Returns the new session UUID string, or None on failure.
    """
    client = get_client()
    if client is None:
        return None
    try:
        result = (
            client.table("chat_sessions")
            .insert({
                "user_id": user_id,
                "title": title,
            })
            .execute()
        )
        return result.data[0]["id"] if result.data else None
    except Exception:
        return None
 
 
def get_sessions(user_id: str) -> list:
    """
    Return all chat sessions for a user, newest first.
    Each item: { id, title, created_at }
    """
    client = get_client()
    if client is None:
        return []
    try:
        result = (
            client.table("chat_sessions")
            .select("id, title, created_at")
            .eq("user_id", user_id)
            .order("created_at", desc=True)
            .execute()
        )
        return result.data or []
    except Exception:
        return []
 
 
def update_session_title(session_id: str, title: str) -> bool:
    """Rename a session. Returns True on success."""
    client = get_client()
    if client is None:
        return False
    try:
        client.table("chat_sessions").update({"title": title}).eq("id", session_id).execute()
        return True
    except Exception:
        return False
 
 
def delete_session(session_id: str) -> bool:
    """
    Delete a session and all its messages (CASCADE handles chat_messages).
    Returns True on success.
    """
    client = get_client()
    if client is None:
        return False
    try:
        client.table("chat_sessions").delete().eq("id", session_id).execute()
        return True
    except Exception:
        return False
 
 
# ── Messages ──────────────────────────────────────────────────────────────────
 
def save_message(session_id: str, role: str, content: str) -> bool:
    """
    Persist a single chat message to chat_messages.
    role must be 'user' or 'assistant' (enforced by DB CHECK constraint).
    Silently skips if Supabase is not configured.
    Returns True on success.
    """
    client = get_client()
    if client is None:
        return False
    try:
        client.table("chat_messages").insert({
            "session_id": session_id,
            "role": role,
            "content": content,
        }).execute()
        return True
    except Exception:
        return False  # Non-critical — don't break the request on DB errors
 
 
def get_history(session_id: str, limit: int = 20) -> list:
    """
    Fetch the last `limit` messages for a session, oldest first.
    Each item: { role, content, created_at }
    """
    client = get_client()
    if client is None:
        return []
    try:
        result = (
            client.table("chat_messages")
            .select("role, content, created_at")
            .eq("session_id", session_id)
            .order("created_at")
            .limit(limit)
            .execute()
        )
        return result.data or []
    except Exception:
        return []