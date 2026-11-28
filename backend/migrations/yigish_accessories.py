"""Create per-detail Yig'ish accessory tables."""

from models import MesYigishAccessory, MesJobYigishAccessory


def upgrade_yigish_accessories(engine):
    MesYigishAccessory.__table__.create(bind=engine, checkfirst=True)
    print("YIGISH ACCESSORY TEMPLATE TABLE READY")

    MesJobYigishAccessory.__table__.create(bind=engine, checkfirst=True)
    print("YIGISH ACCESSORY JOB SNAPSHOT TABLE READY")
