from sqlalchemy import update, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from storage.models import User, Message, Filter


async def upsert_user(
        session: AsyncSession,
        tg_id: int,
        tg_first_name: str = None,
        tg_last_name: str = None,
        tg_username: str = None
) -> None:
    stmt = pg_insert(User).values(
        id=tg_id,
        tg_first_name=tg_first_name,
        tg_last_name=tg_last_name,
        tg_username=tg_username
    ).on_conflict_do_update(
        index_elements=[User.id],
        set_={
            "tg_first_name": tg_first_name,
            "tg_last_name": tg_last_name,
            "tg_username": tg_username
        }
    )
    async with session.begin():
        await session.execute(stmt)

async def update_users_phone(session: AsyncSession, tg_id: int, phone: str) -> None:
    async with session.begin():
        await session.execute(
            update(User)
            .where(User.id == tg_id)
            .values(phone=phone)
        )

async def insert_message(session: AsyncSession, tg_id: int, message_text: str, is_bot: bool) -> None:
    async with session.begin():
        message = Message(
            user_id=tg_id,
            message_text=message_text,
            is_bot=is_bot
        )
        session.add(message)

async def upsert_filter(
        session: AsyncSession,
        tg_id: int,
        district: str,
        rooms: int,
        state: bool,
        budget: int
) -> None:
    stmt = pg_insert(Filter).values(
        user_id=tg_id,
        district=district,
        rooms=rooms,
        state=state,
        budget=budget
    ).on_conflict_do_update(
        index_elements=[Filter.user_id],
        set_={
            "district": district,
            "rooms": rooms,
            "state": state,
            "budget": budget
        }
    )
    async with session.begin():
        await session.execute(stmt)

async def get_last_n_messages(
        session: AsyncSession,
        tg_id: int,
        n: int
) -> list[Message]:
    async with session:
        result = await session.execute(
            select(Message)
            .where(Message.user_id == tg_id)
            .order_by(Message.timestamp.desc())
            .limit(n)
        )
        return list(result.scalars().all())