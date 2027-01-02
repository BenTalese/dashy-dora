"""Make two requests that check-then-write the same thing take turns."""
from uuid import UUID

from sqlalchemy import update

from dora_api.domain.entities.base_entity import BaseEntity
from dora_api.persistence.sqlalchemy_repository import SqlAlchemyRepository


def serialise_on(
    repository: SqlAlchemyRepository, entity_type: type[BaseEntity], entity_id: UUID,
) -> None:
    """Hold `entity_id`'s row until this request commits or rolls back.

    Call it before the "does one exist already?" read. A second request waits
    here, then reads what the first one wrote. It is an UPDATE that changes
    nothing because SQLite has no SELECT ... FOR UPDATE: any write takes its
    database lock, and on Postgres it locks just the one row.

    Rows already loaded in this session are not refreshed, so lock first and
    load after.
    """
    id_column = entity_type.id
    repository.session.execute(
        update(entity_type)
        .where(id_column == entity_id)
        .values({id_column: id_column})
        .execution_options(synchronize_session=False)
    )
