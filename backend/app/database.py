
import sqlite3
import json
import uuid
from pathlib import Path
from datetime import datetime


# Database location
BASE_DIR = Path(__file__).resolve().parent.parent
STORAGE_DIR = BASE_DIR / "storage"
DB_PATH = STORAGE_DIR / "research_copilot.db"


def get_connection():
    STORAGE_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def initialize_database():
    conn = get_connection()
    cursor = conn.cursor()

    try:
        # Documents table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS documents (
                document_id TEXT PRIMARY KEY,
                filename TEXT NOT NULL,
                page_count INTEGER DEFAULT 0,
                chunk_count INTEGER DEFAULT 0,
                status TEXT DEFAULT 'ready',
                uploaded_at TEXT NOT NULL
            )
        """)

        # Chat history table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS chat_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                question TEXT NOT NULL,
                answer TEXT NOT NULL,
                chat_type TEXT DEFAULT 'normal',
                document_ids TEXT,
                sources TEXT,
                created_at TEXT NOT NULL
            )
        """)

        # Conversations table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS conversations (
                conversation_id TEXT PRIMARY KEY,
                title TEXT,
                chat_type TEXT DEFAULT 'normal',
                document_ids TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Safely add conversation_id to older chat_history tables
        columns = [
            row["name"]
            for row in cursor.execute(
                "PRAGMA table_info(chat_history)"
            ).fetchall()
        ]

        if "conversation_id" not in columns:
            cursor.execute("""
                ALTER TABLE chat_history
                ADD COLUMN conversation_id TEXT
            """)

        # Migrate old chats that do not have a conversation
        old_chats = cursor.execute("""
            SELECT *
            FROM chat_history
            WHERE conversation_id IS NULL
            ORDER BY id
        """).fetchall()

        for chat in old_chats:
            conversation_id = str(uuid.uuid4())
            created_at = chat["created_at"] or datetime.now().isoformat()

            try:
                document_ids = json.loads(
                    chat["document_ids"] or "[]"
                )
            except (json.JSONDecodeError, TypeError):
                document_ids = []

            cursor.execute("""
                INSERT INTO conversations (
                    conversation_id,
                    title,
                    chat_type,
                    document_ids,
                    created_at,
                    updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
            """, (
                conversation_id,
                (chat["question"] or "Previous Conversation")[:100],
                chat["chat_type"] or "normal",
                json.dumps(document_ids),
                created_at,
                created_at
            ))

            cursor.execute("""
                UPDATE chat_history
                SET conversation_id = ?
                WHERE id = ?
            """, (conversation_id, chat["id"]))

        conn.commit()

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()


def save_document(
    document_id,
    filename,
    page_count,
    chunk_count
):
    conn = get_connection()
    cursor = conn.cursor()

    try:
        cursor.execute("""
            INSERT OR REPLACE INTO documents (
                document_id,
                filename,
                page_count,
                chunk_count,
                status,
                uploaded_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            document_id,
            filename,
            page_count,
            chunk_count,
            "ready",
            datetime.now().isoformat()
        ))

        conn.commit()

    finally:
        conn.close()


def create_conversation(
    chat_type="normal",
    document_ids=None,
    title=None
):
    conn = get_connection()
    cursor = conn.cursor()

    conversation_id = str(uuid.uuid4())
    now = datetime.now().isoformat()

    try:
        cursor.execute("""
            INSERT INTO conversations (
                conversation_id,
                title,
                chat_type,
                document_ids,
                created_at,
                updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            conversation_id,
            title or "New Conversation",
            chat_type,
            json.dumps(document_ids or []),
            now,
            now
        ))

        conn.commit()

        return {
            "conversation_id": conversation_id,
            "title": title or "New Conversation",
            "chat_type": chat_type,
            "document_ids": document_ids or [],
            "created_at": now,
            "updated_at": now
        }

    finally:
        conn.close()


def save_chat(
    question,
    answer,
    chat_type="normal",
    document_ids=None,
    sources=None,
    conversation_id=None
):
    conn = get_connection()
    cursor = conn.cursor()

    now = datetime.now().isoformat()
    document_ids = document_ids or []
    sources = sources or []

    try:
        if not conversation_id:
            conversation_id = str(uuid.uuid4())

            cursor.execute("""
                INSERT INTO conversations (
                    conversation_id,
                    title,
                    chat_type,
                    document_ids,
                    created_at,
                    updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
            """, (
                conversation_id,
                question[:100],
                chat_type,
                json.dumps(document_ids),
                now,
                now
            ))

        else:
            existing = cursor.execute("""
                SELECT conversation_id
                FROM conversations
                WHERE conversation_id = ?
            """, (conversation_id,)).fetchone()

            if existing is None:
                raise ValueError("Conversation not found")

            cursor.execute("""
                UPDATE conversations
                SET updated_at = ?,
                    title = CASE
                        WHEN title = 'New Conversation' THEN ?
                        ELSE title
                    END
                WHERE conversation_id = ?
            """, (
                now,
                question[:100],
                conversation_id
            ))

        cursor.execute("""
            INSERT INTO chat_history (
                question,
                answer,
                chat_type,
                document_ids,
                sources,
                conversation_id,
                created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            question,
            answer,
            chat_type,
            json.dumps(document_ids),
            json.dumps(sources),
            conversation_id,
            now
        ))

        conn.commit()
        return conversation_id

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()


def get_all_documents():
    conn = get_connection()

    try:
        rows = conn.execute("""
            SELECT *
            FROM documents
            ORDER BY uploaded_at DESC
        """).fetchall()

        return [dict(row) for row in rows]

    finally:
        conn.close()


def get_all_chats():
    conn = get_connection()

    try:
        rows = conn.execute("""
            SELECT *
            FROM chat_history
            ORDER BY id DESC
        """).fetchall()

        result = []

        for row in rows:
            item = dict(row)

            try:
                item["document_ids"] = json.loads(
                    item.get("document_ids") or "[]"
                )
            except (json.JSONDecodeError, TypeError):
                item["document_ids"] = []

            try:
                item["sources"] = json.loads(
                    item.get("sources") or "[]"
                )
            except (json.JSONDecodeError, TypeError):
                item["sources"] = []

            result.append(item)

        return result

    finally:
        conn.close()


def get_all_conversations(document_id=None):
    conn = get_connection()

    try:
        rows = conn.execute("""
            SELECT *
            FROM conversations
            ORDER BY updated_at DESC
        """).fetchall()

        result = []

        for row in rows:
            item = dict(row)

            try:
                ids = json.loads(item.get("document_ids") or "[]")
            except (json.JSONDecodeError, TypeError):
                ids = []

            item["document_ids"] = ids

            if document_id and document_id not in ids:
                continue

            result.append(item)

        return result

    finally:
        conn.close()


def get_conversation_messages(conversation_id):
    conn = get_connection()

    try:
        rows = conn.execute("""
            SELECT *
            FROM chat_history
            WHERE conversation_id = ?
            ORDER BY id ASC
        """, (conversation_id,)).fetchall()

        result = []

        for row in rows:
            item = dict(row)

            try:
                item["document_ids"] = json.loads(
                    item.get("document_ids") or "[]"
                )
            except (json.JSONDecodeError, TypeError):
                item["document_ids"] = []

            try:
                item["sources"] = json.loads(
                    item.get("sources") or "[]"
                )
            except (json.JSONDecodeError, TypeError):
                item["sources"] = []

            result.append(item)

        return result

    finally:
        conn.close()


def get_dashboard_stats():
    conn = get_connection()

    try:
        total_documents = conn.execute("""
            SELECT COUNT(*) FROM documents
        """).fetchone()[0]

        total_chats = conn.execute("""
            SELECT COUNT(*) FROM chat_history
        """).fetchone()[0]

        total_conversations = conn.execute("""
            SELECT COUNT(*) FROM conversations
        """).fetchone()[0]

        total_pages = conn.execute("""
            SELECT COALESCE(SUM(page_count), 0)
            FROM documents
        """).fetchone()[0]

        return {
            "total_documents": total_documents,
            "total_chats": total_chats,
            "total_conversations": total_conversations,
            "total_pages": total_pages
        }

    finally:
        conn.close()