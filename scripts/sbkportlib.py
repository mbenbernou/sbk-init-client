# sbkportlib.py
import os
import logging
from typing import Optional, Tuple, Dict, Any

import psycopg2
from psycopg2.extras import RealDictCursor


logger = logging.getLogger(__name__)


class SBKPortDbClient:
    """
    Simple PostgreSQL client for the SBK portal database.

    Expects a connection string in the DATABASE_URL environment variable,
    unless explicitly provided.
    """

    def __init__(self, database_url: Optional[str] = None) -> None:
        self.database_url = database_url or os.getenv("DATABASE_URL")
        if not self.database_url:
            raise ValueError("DATABASE_URL environment variable is not set and no database_url was provided.")
        self._conn = None

    def _get_connection(self):
        if self._conn is None or self._conn.closed:
            logger.info("Opening new PostgreSQL connection")
            self._conn = psycopg2.connect(self.database_url)
        return self._conn

    def close(self) -> None:
        if self._conn is not None and not self._conn.closed:
            logger.info("Closing PostgreSQL connection")
            self._conn.close()
            self._conn = None

    def get_client_requester_user(
        self, enterprise_code: str
    ) -> Optional[Tuple[int, Optional[str]]]:
        """
        Returns (requester_user_id, billing_profile) for a given client enterprise_code.
        """
        sql = "SELECT requester_user_id, billing_profile FROM clients WHERE enterprise_code = %s;"
        conn = self._get_connection()
        with conn.cursor() as cur:
            cur.execute(sql, (enterprise_code,))
            row = cur.fetchone()
            if not row:
                logger.warning("No client found with enterprise_code '%s'", enterprise_code)
                return None
            return row[0], row[1]

    def get_user_by_id(self, user_id: int) -> Optional[Dict[str, Any]]:
        """
        Returns user data (first_name, last_name, email) for the given user id.
        """
        sql = "SELECT first_name, last_name, email FROM users WHERE id = %s;"
        conn = self._get_connection()
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(sql, (user_id,))
            row = cur.fetchone()
            if not row:
                logger.warning("No user found with id '%s'", user_id)
                return None
            return dict(row)
