from sqlalchemy import Column, Integer, String, Boolean, ForeignKey, BigInteger, update, DateTime, func
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()


class User(Base):
    __tablename__ = "users"

    id = Column(BigInteger, primary_key=True)
    tg_first_name = Column(String)
    tg_last_name = Column(String)
    tg_username = Column(String)
    name = Column(String)
    phone = Column(String)
    registered_at = Column(DateTime(timezone=True), server_default=func.now())

    messages = relationship("Message", back_populates="user", cascade="all, delete-orphan")
    filter = relationship("Filter", uselist=False, back_populates="user", cascade="all, delete-orphan")


class Message(Base):
    __tablename__ = "messages"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(BigInteger, ForeignKey('users.id'), nullable=False)
    message_text = Column(String, nullable=False)
    is_bot = Column(Boolean, default=False)
    timestamp = Column(DateTime(timezone=True), default=func.now(), server_default=func.now())

    user = relationship("User", back_populates="messages")

class Filter(Base):
    __tablename__ = "filters"

    user_id = Column(BigInteger, ForeignKey('users.id'), primary_key=True)
    district = Column(String, nullable=True)
    rooms = Column(Integer, nullable=True)
    state = Column(Boolean, nullable=True)
    budget = Column(Integer, nullable=True)

    user = relationship("User", back_populates="filter")