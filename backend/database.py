from sqlalchemy import URL, create_engine
from sqlalchemy.orm import DeclarativeBase, Session

from backend.config import settings

database_url = URL.create(
    drivername="postgresql+psycopg",
    username=settings.postgres_user,
    password=settings.postgres_password.get_secret_value(),
    host=settings.postgres_host,
    port=settings.postgres_port,
    database=settings.postgres_db,
)

engine = create_engine(database_url, pool_pre_ping=True)


class Base(DeclarativeBase):
    pass


def get_db():
    with Session(engine) as session:
        yield session
