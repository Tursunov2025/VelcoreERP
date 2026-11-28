from sqlalchemy import inspect


MIGRATION_NAME = "2026_11_14_detail_print_jobs"


def upgrade(engine) -> None:
    from models import DetailPrintJob

    DetailPrintJob.__table__.create(bind=engine, checkfirst=True)

    inspector = inspect(engine)
    if "detail_print_jobs" not in inspector.get_table_names():
        raise RuntimeError("detail_print_jobs table was not created")

    print("DETAIL PRINT JOBS MIGRATION COMPLETED")
