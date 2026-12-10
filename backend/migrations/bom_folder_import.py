def upgrade(engine):
    from models import (
        BomFolderImportBatch,
        BomFolderImportBatchRow,
        BomFolderImportProject,
        BomFolderImportSource,
    )

    for model in (
        BomFolderImportProject,
        BomFolderImportBatch,
        BomFolderImportBatchRow,
        BomFolderImportSource,
    ):
        model.__table__.create(bind=engine, checkfirst=True)
