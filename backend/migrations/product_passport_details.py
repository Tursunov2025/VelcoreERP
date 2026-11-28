"""Link finished-product passports to the detail QR identities they contain."""

from sqlalchemy import inspect


def upgrade(engine) -> None:
    from models import ProductPassportDetail

    ProductPassportDetail.__table__.create(bind=engine, checkfirst=True)
    inspector = inspect(engine)
    if "product_passport_details" not in inspector.get_table_names():
        raise RuntimeError("product_passport_details table was not created")
    print("PRODUCT PASSPORT DETAIL LINK READY")
