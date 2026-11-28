from sqlalchemy import inspect

MIGRATION_NAME = "2026_11_13_mes_detail_qr"


def upgrade(engine) -> None:
    from models import MesDetailQR

    MesDetailQR.__table__.create(bind=engine, checkfirst=True)

    inspector = inspect(engine)
    if "mes_detail_qrs" not in inspector.get_table_names():
        raise RuntimeError("mes_detail_qrs table was not created")

    print("MES DETAIL QR MIGRATION COMPLETED")
