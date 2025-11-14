import os

import aiohttp
from dotenv import load_dotenv

load_dotenv()

API_KEY = os.getenv("API_KEY")

async def find_offers(
        district_id: int | None,
        microdistrict_id: int | None,
        condition_in: list[int],
        rooms_in: int,
        price_max: int,
        limit: int = 3,
        offset: int = 0
) -> dict:
    if not district_id and not microdistrict_id:
        raise ValueError("Either district_id or microdistrict_id must be provided.")

    async with aiohttp.ClientSession() as session:
        payload = {
            "key": API_KEY,
            "district_id": [district_id] if district_id else None,
            "microarea_id": [microdistrict_id] if microdistrict_id else None,
            "condition_in": condition_in,
            "rooms_in": [rooms_in],
            "price_max": price_max,
            "section": "secondary",
            "limit": limit,
            "offset": offset
        }
        payload = {k: v for k, v in payload.items() if v is not None}
        print(payload)
        async with session.post("https://bots2.tira.com.ua:8443/api/get_apartments", json=payload) as response:
            return await response.json()

