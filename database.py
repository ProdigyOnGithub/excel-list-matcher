from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base

from config import config

DATABASE_URL = config.resolved_database_url

engine = create_engine(DATABASE_URL, echo=False, future=True)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()


def init_db():
    """Create legacy SQLAlchemy tables if they don't exist."""
    Base.metadata.create_all(bind=engine)
