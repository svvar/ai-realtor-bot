import asyncio
import json
import random

from aiogram import types, F, Router
from aiogram.filters import Command
from aiogram.utils.keyboard import ReplyKeyboardBuilder
from aiogram.fsm.context import FSMContext
from aiogram.enums import ParseMode, ChatAction
from sqlalchemy.ext.asyncio import AsyncSession

from ext.ai import get_initial_state, get_next_empty_slot, get_reaction_for_dumb_user, extract_data_and_analyze, \
    analyze_districts, analyze_after_results_shown
from ext.api_calls import find_offers
from ext.spreadsheets import WELCOME_MESSAGES, QUESTIONS, OBJECTIONS, REACTIONS, add_view_record
from states import DialogStates
from storage.operations import upsert_user, upsert_filter, update_users_phone, insert_message, get_last_n_messages

router = Router()

@router.message(Command("start"))
async def cmd_start(message: types.Message, state: FSMContext, db_session: AsyncSession):
    await state.clear()
    await upsert_user(db_session, message.from_user.id, message.from_user.first_name, message.from_user.last_name, message.from_user.username)

    await message.bot.send_chat_action(message.chat.id, ChatAction.TYPING)
    await message.answer(random.choice(WELCOME_MESSAGES))
    await insert_message(db_session, message.from_user.id, message.text, is_bot=True)
    await message.bot.send_chat_action(message.chat.id, ChatAction.TYPING)

    initial_slots = get_initial_state()
    await state.set_state(DialogStates.collecting)

    await asyncio.sleep(1)
    first_question_key = get_next_empty_slot(initial_slots)
    question_text = random.choice(QUESTIONS[first_question_key])

    await state.update_data(slots=initial_slots, current_question=first_question_key, current_slot=first_question_key)
    await message.answer(question_text)
    await insert_message(db_session, message.from_user.id, question_text, is_bot=True)


@router.message(DialogStates.collecting, F.text)
async def process_data_message(message: types.Message, state: FSMContext, db_session: AsyncSession):
    user_response = message.text
    await insert_message(db_session, message.from_user.id, user_response, is_bot=False)
    data = await state.get_data()

    slots = data['slots']
    current_slot = data['current_slot']

    await message.bot.send_chat_action(message.chat.id, ChatAction.TYPING)
    last_messages = await get_last_n_messages(db_session, message.from_user.id, n=6)
    ai_response = await extract_data_and_analyze(
        last_messages, slots
    )

    analysis_status = ai_response.get("analysis_status", "MODEL_ERROR")
    updated_slots = ai_response.get("updated_slots", slots)

    await state.update_data(slots=updated_slots)

    if analysis_status != "SUCCESS":
        await message.bot.send_chat_action(message.chat.id, ChatAction.TYPING)

        last_messages = await get_last_n_messages(db_session, message.from_user.id, n=6)
        ai_response_2 = await get_reaction_for_dumb_user(last_messages, analysis_status)
        trigger = ai_response_2.get("trigger", None)
        response = ai_response_2.get("response", None)
        if trigger:
            if analysis_status == "OBJECTION" and trigger in OBJECTIONS:
                response = random.choice(OBJECTIONS[trigger])
            elif analysis_status == "IRRELEVANT" and trigger in REACTIONS:
                response = random.choice(REACTIONS[trigger])

        await message.answer(response)
        await insert_message(db_session, message.from_user.id, response, is_bot=True)
        return

    district_checked = False
    if current_slot == 'district':
        district_checked = True
        district_value = updated_slots.get('district', '')
        if not district_value:
            return

        district_analysis = await analyze_districts(district_value)
        if district_analysis.get("type") is None:
            await message.answer(district_analysis['answer'] if 'answer' in district_analysis else district_analysis['response'])
            await insert_message(db_session, message.from_user.id, district_value, is_bot=True)
            return

        district_type = district_analysis.get("type")
        district_id = district_analysis.get("id")
        await state.update_data(district_id=district_id, district_type=district_type)

    next_slot_key = get_next_empty_slot(updated_slots)

    if next_slot_key is None:
        if not district_checked:
            district_value = updated_slots.get('district', '')
            if not district_value:
                return

            district_analysis = await analyze_districts(district_value)
            if district_analysis.get("type") is None:
                await message.answer(
                    district_analysis['answer'] if 'answer' in district_analysis else district_analysis['response'])
                await insert_message(db_session, message.from_user.id, district_value, is_bot=True)
                return

            district_type = district_analysis.get("type")
            district_id = district_analysis.get("id")
            await state.update_data(district_id=district_id, district_type=district_type)


        share_kb = ReplyKeyboardBuilder()
        share_kb.button(text="Поділитися контактом", request_contact=True)

        positive_answer = ("Я вже підібрав для вас кілька варіантів по ваших фільтрах. "
                           "Будь ласка, поділіться вашим номером, щоб я міг відправити результати.")
        await message.answer(positive_answer, reply_markup=share_kb.as_markup(resize_keyboard=True, one_time_keyboard=True))
        await insert_message(db_session, message.from_user.id, positive_answer, is_bot=True)

        await upsert_filter(db_session, message.from_user.id, updated_slots['district'], int(updated_slots['rooms']),
                            bool(updated_slots['state']), int(updated_slots['budget']))
        await state.set_state(DialogStates.sharing_contact)
    else:
        # наступне запитання
        next_question_text = random.choice(QUESTIONS[next_slot_key])
        await state.update_data(current_question=next_question_text, current_slot=next_slot_key)
        await message.answer(next_question_text)
        await insert_message(db_session, message.from_user.id, next_question_text, is_bot=True)


def format_result_item(item: dict) -> str:
    addr = item.get('address', {})
    building = item.get('building', {})
    prices = item.get('prices', {})

    address_parts = [
        addr.get('city'),
        addr.get('district', '').replace('р-н', 'район'),
        f"вул. {addr.get('street')}" if addr.get('street') else None,
        addr.get('house')
    ]
    full_address = ", ".join(part for part in address_parts if part)

    description = item.get('description', 'Опис відсутній.')
    description = description.replace(f"ID {item.get('id', '')}", "").strip()
    description = description.replace("\r\n\r\n", "\n")

    caption_parts = [
        f"🏡 <b>{item.get('title', 'N/A')}</b>\n",
        f"📍 <b>Адреса:</b> {full_address}",
        f"📐 <b>Площа:</b> Загальна - {item.get('area_total', 'N/A')} м², Житлова - {item.get('area_living', 'N/A')} м², Кухня - {item.get('area_kitchen', 'N/A')} м²",
        f"🛋️ <b>Кількість кімнат:</b> {item.get('rooms', 'N/A')}",
        f"🏢 <b>Поверх:</b> {item.get('floor', '?')} з {item.get('floors_total', '?')}",
        f"🛠️ <b>Стан:</b> {item.get('condition', 'N/A')}\n",
        "<b>Опис:</b>",
        f"{description}\n",
        "<b>Деталі будинку:</b>",
        f"▪️ Висота стелі: {building.get('ceiling_height', '?')} м",
        f"▪️ Пасажирський ліфт: {'Так' if building.get('elevator_passenger') else 'Ні'}\n",
        f"💰 <b>Ціна:</b> {int(prices.get('value', 0))} USD\n",
        f"ID: {item.get('id')}"
    ]

    return "\n".join(caption_parts)


async def send_3_offers(message: types.Message, state: FSMContext, db_session: AsyncSession, offset: int = 0):
    state_data = await state.get_data()
    slots = state_data["slots"]
    district_type = state_data["district_type"]
    district_id = state_data["district_id"]

    if slots["state"]:
        condition_in = [7, 8]  # З ремонтом
    else:
        condition_in = [6, 9, 14, 18]   # під ремонт

    offers_results = await find_offers(
        district_id=district_id if district_type == "district" else None,
        microdistrict_id=district_id if district_type == "microdistrict" else None,
        condition_in=condition_in,
        rooms_in=int(slots["rooms"]),
        price_max=int(slots["budget"]),
        offset=offset
    )

    for item in offers_results.get('items', []):
        formatted_message = format_result_item(item)
        media = []
        for photo_obj in json.loads(item['photos'][0])[:10]:
            photo_rel_url = photo_obj.get('url')
            photo_url = f'https://re24.com.ua/{photo_rel_url}' if photo_rel_url and not photo_rel_url.startswith('https://re24.com.ua') else photo_rel_url
            media.append(types.InputMediaPhoto(media=photo_url))

        if media:
            try:
                media[0].caption = formatted_message
                media[0].parse_mode = ParseMode.HTML
                await message.answer_media_group(media=media)
            except Exception:
                await message.answer(formatted_message, parse_mode=ParseMode.HTML)
        else:
            await message.answer(formatted_message, parse_mode=ParseMode.HTML)
        await insert_message(db_session, message.from_user.id, formatted_message, is_bot=True)

        await message.bot.send_chat_action(message.chat.id, ChatAction.TYPING)
        await asyncio.sleep(0.8)

    if 'count' in offers_results and not offset:
        more_variants_text = f'За вашими фільтрами знайдено ще {int(offers_results["count"]) - offset} варіантів.'
        await message.answer(more_variants_text)
        await insert_message(db_session, message.from_user.id, more_variants_text, is_bot=True)

    await state.update_data(offers_offset=offset)


@router.message(DialogStates.sharing_contact, F.contact)
async def process_contact_share(message: types.Message, state: FSMContext, db_session: AsyncSession):
    contact = message.contact
    await update_users_phone(db_session, message.from_user.id, contact.phone_number)
    await insert_message(db_session, message.from_user.id, contact.phone_number, is_bot=False)
    await state.update_data(phone=contact.phone_number)

    await message.bot.send_chat_action(message.chat.id, ChatAction.TYPING)
    await send_3_offers(message, state, db_session)
    await state.set_state(DialogStates.further_conversation)


@router.message(DialogStates.further_conversation, F.text)
async def process_further_conversation(message: types.Message, state: FSMContext, db_session: AsyncSession):
    user_response = message.text
    await insert_message(db_session, message.from_user.id, user_response, is_bot=False)
    await message.bot.send_chat_action(message.chat.id, ChatAction.TYPING)

    state_data = await state.get_data()
    slots = state_data["slots"]

    if slots["state"]:
        condition_in = [7, 8]  # З ремонтом
    else:
        condition_in = [6, 9, 14, 18]   # під ремонт

    await message.bot.send_chat_action(message.chat.id, ChatAction.TYPING)
    last_messages = await get_last_n_messages(db_session, message.from_user.id, n=6)
    ai_response = await analyze_after_results_shown(
        last_messages
    )
    action = ai_response

    if action and action.startswith("VIEW"):
        if action == 'VIEW':
            msg = "Яка квартира вас зацікавила?"
            await message.answer(msg)
            await insert_message(db_session, message.from_user.id, msg, is_bot=True)
        else:
            parts = action.split("_")
            wanted_id = None
            if len(parts) == 2:
                wanted_n = int(parts[-1])
                district_type = state_data["district_type"]
                district_id = state_data["district_id"]

                offers_results = await find_offers(
                    district_id=district_id if district_type == "district" else None,
                    microdistrict_id=district_id if district_type == "microdistrict" else None,
                    condition_in=condition_in,
                    rooms_in=int(slots["rooms"]),
                    price_max=int(slots["budget"]),
                    offset=state_data["offers_offset"]
                )
                target = offers_results["items"][wanted_n-1]
                wanted_id = target["id"]

            elif len(parts) == 3:
                wanted_id = int(parts[-1])

            msg = f"Добре, записав вас на перегляд квартири ID:{wanted_id}. Очікуйте на дзвінок рієлтора."
            await message.answer(msg)
            await insert_message(db_session, message.from_user.id, msg, is_bot=True)
            await asyncio.to_thread(add_view_record, message.from_user.id, slots["name"], state_data["phone"], wanted_id)

    elif action == "MORE":
        offset = state_data.get("offers_offset", 0) + 3
        msg = "Ось ще кілька варіантів по вашому запиту:"
        await message.answer(msg)
        await insert_message(db_session, message.from_user.id, msg, is_bot=True)
        await send_3_offers(message, state, db_session, offset=offset)
    else:
        msg = "Хочете записатися на перегляд якоїсь з показаних квартир, чи переглянути ще кілька?\n\nДля пошуку по нових параметрах відправте /start."
        await message.answer(msg)
        await insert_message(db_session, message.from_user.id, msg, is_bot=True)

