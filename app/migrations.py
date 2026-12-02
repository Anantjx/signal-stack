"""Upgrade the original upload-only documents table without discarding stored data."""

from sqlalchemy import Engine, inspect

from app.db import Base
from app.models.discovery import Document


def initialize_schema(engine: Engine) -> None:
    with engine.begin() as connection:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        inspector = inspect(connection)
        if inspector.has_table("documents") and "title" not in {
            column["name"] for column in inspector.get_columns("documents")
        }:
            connection.exec_driver_sql("ALTER TABLE documents RENAME TO previous_documents")
            Document.__table__.create(connection)
            connection.exec_driver_sql("""
                INSERT INTO documents (id, source_id, company_id, url, content_hash, text,
                                       title, evidence_snippet, first_seen, last_seen, published_at)
                SELECT d.id, d.source_id, d.company_id, d.url, d.content_hash, d.text,
                       s.title, COALESCE(s.evidence_snippet, SUBSTR(d.text, 1, 480)),
                       d.first_seen, d.last_seen, d.published_at
                FROM previous_documents d JOIN sources s ON s.id = d.source_id
            """)
            connection.exec_driver_sql("DROP TABLE previous_documents")
        Base.metadata.create_all(connection)
