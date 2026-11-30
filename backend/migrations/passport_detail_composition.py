"""Passport detail composition columns.

Prepared only. This module is not registered in run_migrations() and must not
be executed until the schema change is explicitly approved.

Existing QR serials, tokens, and passport rows are not updated. The only
write to an existing QR row is the new source column, filled with the
constant default "production".

Downgrade refuses while warehouse QR rows or composition links exist, so it
cannot collapse two identities that share a BOM unit index.
"""

from sqlalchemy import inspect, text

MIGRATION_NAME = "2026_11_28_passport_detail_composition"

_DETAIL_INDEXES = (
    ("ix_mes_detail_qrs_source", "mes_detail_qrs", "source"),
)
_LINK_INDEXES = (
    ("ix_product_passport_details_bom_line_id", "product_passport_details", "bom_line_id"),
)


def _columns(conn, table: str) -> set[str]:
    return {col["name"] for col in inspect(conn).get_columns(table)}


def _pg_constraint_names(conn, table: str) -> set[str]:
    rows = conn.execute(
        text(
            """
            SELECT con.conname
            FROM pg_constraint con
            JOIN pg_class rel ON rel.oid = con.conrelid
            JOIN pg_namespace nsp ON nsp.oid = rel.relnamespace
            WHERE nsp.nspname = 'public' AND rel.relname = :table
            """
        ),
        {"table": table},
    ).fetchall()
    return {row[0] for row in rows}


def _pg_index_names(conn, table: str) -> set[str]:
    rows = conn.execute(
        text(
            """
            SELECT indexname
            FROM pg_indexes
            WHERE schemaname = 'public' AND tablename = :table
            """
        ),
        {"table": table},
    ).fetchall()
    return {row[0] for row in rows}


def _add_constraint(conn, names: set[str], name: str, statement: str) -> None:
    if name not in names:
        conn.execute(text(statement))
        names.add(name)


def _ensure_indexes(conn, indexes) -> None:
    for name, table, column in indexes:
        if name in _pg_index_names(conn, table):
            continue
        conn.execute(text(f"CREATE INDEX {name} ON {table} ({column})"))


def upgrade(engine) -> None:
    with engine.begin() as conn:
        detail_columns = _columns(conn, "mes_detail_qrs")
        if "source" not in detail_columns:
            conn.execute(text(
                "ALTER TABLE mes_detail_qrs "
                "ADD COLUMN source VARCHAR(16) NOT NULL DEFAULT 'production'"
            ))

        link_columns = _columns(conn, "product_passport_details")
        link_ddl = {
            "bom_line_id": "INTEGER",
            "finished_unit_index": "INTEGER",
            "slot_index": "INTEGER",
            "source": "VARCHAR(16)",
        }
        for name, ddl in link_ddl.items():
            if name not in link_columns:
                conn.execute(text(
                    f"ALTER TABLE product_passport_details ADD COLUMN {name} {ddl}"
                ))

        if engine.dialect.name != "postgresql":
            return

        detail_names = _pg_constraint_names(conn, "mes_detail_qrs")
        if "uq_mes_detail_qr_bom_unit" in detail_names:
            conn.execute(text(
                "ALTER TABLE mes_detail_qrs "
                "DROP CONSTRAINT uq_mes_detail_qr_bom_unit"
            ))
            detail_names.discard("uq_mes_detail_qr_bom_unit")
        _add_constraint(
            conn,
            detail_names,
            "uq_mes_detail_qr_bom_source_unit",
            "ALTER TABLE mes_detail_qrs "
            "ADD CONSTRAINT uq_mes_detail_qr_bom_source_unit "
            "UNIQUE (bom_line_id, source, unit_index)",
        )
        _add_constraint(
            conn,
            detail_names,
            "ck_mes_detail_qr_source",
            "ALTER TABLE mes_detail_qrs "
            "ADD CONSTRAINT ck_mes_detail_qr_source "
            "CHECK (source IN ('production', 'warehouse'))",
        )

        link_names = _pg_constraint_names(conn, "product_passport_details")
        _add_constraint(
            conn,
            link_names,
            "uq_product_passport_detail_slot",
            "ALTER TABLE product_passport_details "
            "ADD CONSTRAINT uq_product_passport_detail_slot "
            "UNIQUE (passport_id, bom_line_id, slot_index)",
        )
        _ensure_indexes(conn, _DETAIL_INDEXES + _LINK_INDEXES)


def downgrade(engine) -> None:
    """Reverse the additive schema only while composition data is absent."""
    if engine.dialect.name != "postgresql":
        raise RuntimeError("Downgrade is implemented for PostgreSQL only")

    with engine.begin() as conn:
        detail_columns = _columns(conn, "mes_detail_qrs")
        link_columns = _columns(conn, "product_passport_details")
        if "source" in detail_columns:
            warehouse_rows = conn.execute(text(
                "SELECT COUNT(*) FROM mes_detail_qrs WHERE source <> 'production'"
            )).scalar()
            if warehouse_rows:
                raise RuntimeError(
                    "Downgrade refused: warehouse detail QR rows exist"
                )
        if {"bom_line_id", "finished_unit_index", "slot_index", "source"} & link_columns:
            composed = conn.execute(text(
                """
                SELECT COUNT(*) FROM product_passport_details
                WHERE bom_line_id IS NOT NULL
                   OR finished_unit_index IS NOT NULL
                   OR slot_index IS NOT NULL
                   OR source IS NOT NULL
                """
            )).scalar()
            if composed:
                raise RuntimeError(
                    "Downgrade refused: passport composition links exist"
                )

        for name, table in (
            ("uq_mes_detail_qr_bom_source_unit", "mes_detail_qrs"),
            ("ck_mes_detail_qr_source", "mes_detail_qrs"),
            ("uq_product_passport_detail_slot", "product_passport_details"),
        ):
            names = _pg_constraint_names(conn, table)
            if name in names:
                conn.execute(text(f"ALTER TABLE {table} DROP CONSTRAINT {name}"))

        detail_names = _pg_constraint_names(conn, "mes_detail_qrs")
        if "uq_mes_detail_qr_bom_unit" not in detail_names and "source" in detail_columns:
            conn.execute(text(
                "ALTER TABLE mes_detail_qrs "
                "ADD CONSTRAINT uq_mes_detail_qr_bom_unit "
                "UNIQUE (bom_line_id, unit_index)"
            ))

        for name, table, _column in _DETAIL_INDEXES + _LINK_INDEXES:
            if name in _pg_index_names(conn, table):
                conn.execute(text(f"DROP INDEX {name}"))

        if "source" in _columns(conn, "mes_detail_qrs"):
            conn.execute(text("ALTER TABLE mes_detail_qrs DROP COLUMN source"))
        for name in ("bom_line_id", "finished_unit_index", "slot_index", "source"):
            if name in _columns(conn, "product_passport_details"):
                conn.execute(text(
                    f"ALTER TABLE product_passport_details DROP COLUMN {name}"
                ))
