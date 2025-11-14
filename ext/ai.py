import json
import logging
import os

from tenacity import retry, stop_after_attempt, wait_exponential,  retry_if_exception_type, before_sleep_log
from dotenv import load_dotenv, find_dotenv
from google import genai
from google.genai.types import GenerateContentConfig

from ext.spreadsheets import OBJECTIONS, REACTIONS, DISTRICTS, MICRODISTRICTS
from storage import Message

load_dotenv(find_dotenv())

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
if not GEMINI_API_KEY:
    raise ValueError("GEMINI_API_KEY is not set in environment variables.")

ai_client = genai.Client(api_key=GEMINI_API_KEY)

config = GenerateContentConfig(
    response_mime_type="application/json",
    system_instruction=f"""
    Ти - рієлтор. Мета - заповнити JSON-об'єкт інформацією користувача зібраною в ході природної розмови. Спілкуйся як жива людина, в формальному стилі.

    Схема даних, яку треба отримати:
    {{
        "name": "Ім'я користувача та прізвище, якщо вказав",
        "district": "район (або кілька районів) міста Одеси (це може бути офіційна назва району або якась історична яку використовують місцеві жителі)",
        "rooms": "Кількість кімнат бажаної квартири (ціле число, більше 0). Якщо користувач вказав діапазон - візьми більше значення",
        "state": "З ремонтом чи без ремонту (булеве значення: true/false)",
        "budget": "Бюджет покупки у доларах (більше 0)"
    }}


    Після кожної відповіді користувача ти повинен проаналізувати її та повернути JSON-об'єкт з ТАКОЮ структурою:
    {{
      "analysis_status": "*КОД_СТАТУСУ*",
      "updated_slots": {{ ... }},
    }}

    --- Структура твоєї відповіді ---
    1.  Можливі значення для analysis_status:
        "SUCCESS": Відповідь користувача має дані для того щоб оновити слоти.
        "OBJECTION": Відповідь користувача містить заперечення, які треба обробити.
        "IRRELEVANT": Відповідь не стосується запитання.
        "INVALID_DATA": Відповідь стосується запитання, але дані невалідні (напр., '123' як ім'я).
        "AMBIGUOUS": Відповідь нечітка, бот не впевнений що відповісти.

    2.  updated_slots треба оновити на основі відповіді користувача. Якщо дані валідні, онови відповідний слот. Якщо ні, залиш його як є.
        Завдання буде виконаним коли всі слоти будуть не null. Повертати треба всі слоти кожного разу. 
    """
)

dumb_user_config = GenerateContentConfig(
    response_mime_type="application/json",
    system_instruction=f"""
    Ти - рієлтор. Мета - зібрати інформацію в ході розмови. Спілкуйся природньо, як жива людина, в формальному стилі.

    Схема даних, яку треба отримати (заповнити ці слоти):
    {{
        "name": "Ім'я користувача та прізвище, якщо вказав",
        "district": "район міста Одеси (це може бути офіційна назва району або якась історична яку використовують місцеві жителі)",
        "rooms": "Кількість кімнат бажаної квартири (ціле число, більше 0). Якщо користувач вказав діапазон - візьми більше значення",
        "state": "З ремонтом чи без ремонту (булеве значення: true/false)",
        "budget": "Бюджет покупки у доларах (більше 0, якщо вказано діапазон - візьми більше значення)"
    }}

    Після аналізу відповіді користувача визначається статус з наступними можливими значеннями:
        "SUCCESS": Відповідь користувача має дані для того щоб оновити слоти.
        "OBJECTION": Відповідь користувача містить заперечення, які треба обробити.
        "IRRELEVANT": Відповідь не стосується запитання.
        "INVALID_DATA": Відповідь стосується запитання, але дані невалідні (напр., '123' як ім'я).
        "AMBIGUOUS": Відповідь нечітка, бот не впевнений що відповісти.

    Після аналізу відповіді користувача було визначено, що вона не містить корисної інформації для оновлення слотів.

    Тобі потрібно повернути такий JSON-об'єкт:
    {{
        "trigger": "*ВИЗНАЧЕНИЙ_ТРИГЕР*",
        "response": "*ВІДПОВІДЬ_БОТА*"
    }}

    -- Правила вибору trigger --
    Якщо статус OBJECTION спробуй підібрати тип заперечення із наступних варіантів: {OBJECTIONS.keys()}
    Якщо жодний варіант не підходить то trigger - null

    Якщо статус IRRELEVANT, спробуй підібрати trigger із наступних варіантів: {REACTIONS.keys()}
    Якщо жоден варіант не підходить то trigger - null

    Для інших статусів trigger - null.

    В поле response додай відповідь бота-рієлтора яка допоможе повернути розмову в потрібне русло і отримати дані від користувача --
    -- КІНЕЦЬ ПРАВИЛ --

    """
)

further_conversation_config = GenerateContentConfig(
    response_mime_type="application/json",
    system_instruction=f"""
    Ти - рієлтор. Ти спілкуєшся з клієнтами природно, як жива людина, в формальному стилі.

    В процесі розмови від користувача було зібрано наступні дані:
    {{
        "name": "Ім'я користувача та прізвище, якщо вказав",
        "district": "район (або кілька районів) міста Одеси (це може бути офіційна назва району або якась історична яку використовують місцеві жителі)",
        "rooms": "Кількість кімнат бажаної квартири (ціле число, більше 0)",
        "state": "З ремонтом чи без ремонту (булеве значення: true/false)",
        "budget": "Бюджет покупки у доларах (більше 0)"
    }}
    На основі цих даних ти показав користувачу 3 варіанти квартир, та сказав що є ще деяка кількість варіантів.
    
    Розмова продовжується. Продовжуй аналізувати повідомлення клієнта та визнач чи містять його останні повідомлення:
       1. Загальне бажання записатися на перегляд квартири - поверни у відповідь рядок-слово VIEW
       2. Бажання записатися на перегляд конкретної квартири (з останніх трьох показаних) - поверни у відповідь рядок-слово VIEW_<N>, де N - номер квартири (1, 2 або 3)
       3. Бажання записатися на перегляд конкретної квартири (за її ID) - поверни у відповідь рядок-слово VIEW_ID_<ID_КВАРТИРИ>
       4. Бажання отримати більше варіантів квартир - поверни у відповідь рядок-слово MORE
       
       інакше повени null.

    """
)


def get_initial_state():
    return {
        "name": None,
        "district": None,
        "rooms": None,
        "state": None,
        "budget": None
    }


def get_next_empty_slot(slots):
    for key, value in slots.items():
        if value is None:
            return key
    return None

@retry(wait=wait_exponential(min=0.5, max=6), stop=stop_after_attempt(4), reraise=True)
async def _generate_content_with_retry(**kwargs):
    return await ai_client.aio.models.generate_content(**kwargs)

async def extract_data_and_analyze(last_messages: list[Message], current_slots: dict) -> dict:
    last_messages = sorted(last_messages, key=lambda m: m.timestamp)

    prompt = f"""
    Дані слотів до відповіді користувача:
    {json.dumps(current_slots, indent=2, ensure_ascii=False)}

    Останні 6 повідомлень в розмові (від старішого до останнього):
    {json.dumps([{'role': 'Рієлтор' if msg.is_bot else 'Клієнт', 'message_text': '*Оголошення (квартира)*' if '<b>Опис:</b>' in msg.message_text else msg.message_text} 
                 for msg in last_messages], indent=2, ensure_ascii=False)}
                 
    """

    try:
        response = await _generate_content_with_retry(
            model="gemini-2.5-flash",
            config=config,
            contents=prompt
        )
        return json.loads(response.text)
    except Exception as e:
        logging.error(f"Помилка аналізу Gemini: {e}")
        return {
            "analysis_status": "MODEL_ERROR",
            "response": 'Помилка: **AI модель недоступна**'
        }


async def get_reaction_for_dumb_user(last_messages: list[Message], analysis_status: str) -> dict:
    last_messages = sorted(last_messages, key=lambda m: m.timestamp)

    prompt = f"""
    Статус останньої відповіді клієнта відповіді визначено як:
    "{analysis_status}"
    
    Останні 6 повідомлень в розмові (від старішого до останнього):
    {json.dumps([{'role': 'Рієлтор' if msg.is_bot else 'Клієнт', 'message_text': '*Оголошення (квартира)*' if '<b>Опис:</b>' in msg.message_text else msg.message_text} 
                 for msg in last_messages], indent=2, ensure_ascii=False)}
    """
    try:
        response = await _generate_content_with_retry(
            model="gemini-2.5-flash",
            config=dumb_user_config,
            contents=prompt
        )
        return json.loads(response.text)
    except Exception as e:
        logging.error(f"Помилка аналізу Gemini для non-success реакції: {e}")
        return {
            "analysis_status": "MODEL_ERROR",
            "response": 'Помилка: **AI модель недоступна**'
        }


async def analyze_districts(district_value: str) -> dict:
    prompt = f"""
    Ти - Рієлтор, котрий працює в місті Одесі. Користувач вказав бажаний район як "{district_value}".:

    Здійсни пошук по списку районів та мікрорайонів міста та визнач тип відповіді (район чи мікрорайон) та визнач ID цього району/мікрорайону.
    Якщо підходящого результату не знайдено, перепитай користувача (згенеруй нове питання). Спілкуйся природньо, як жива людина, в формальному стилі.

    Формат відповіді:
    {{
        "type": "district" АБО "microdistrict" АБО null,
        "id": "ID_району_або_мікрорайону" АБО null,
        "answer": "Текст відповіді користувачу, якщо не знайдено відповідного району/мікрорайону, інакше null"
    }}

    Список районів міста Одеси:
    {json.dumps(DISTRICTS, ensure_ascii=False, indent=2)}

    Список мікрорайонів міста Одеси:
    {json.dumps(MICRODISTRICTS, ensure_ascii=False, indent=2)}
    """

    try:
        response = await _generate_content_with_retry(
            model="gemini-2.5-flash",
            config=GenerateContentConfig(response_mime_type="application/json"),
            contents=prompt,
        )
        return json.loads(response.text)
    except Exception as e:
        logging.error(f"Помилка аналізу Gemini для non-success реакції: {e}")
        return {
            "analysis_status": "MODEL_ERROR",
            "response": 'Помилка: **AI модель недоступна**'
        }


async def analyze_after_results_shown(last_messages: list[Message]) -> str | None:
    last_messages = sorted(last_messages, key=lambda m: m.timestamp)

    prompt = f"""
    Останні 6 повідомлень в розмові (від старішого до останнього):
    {json.dumps([{'role': 'Рієлтор' if msg.is_bot else 'Клієнт', 'message_text': '*Оголошення (квартира)*' if '<b>Опис:</b>' in msg.message_text else msg.message_text} 
                 for msg in last_messages], indent=2, ensure_ascii=False)}
    """

    try:
        response = await _generate_content_with_retry(
            model="gemini-2.5-flash",
            config=further_conversation_config,
            contents=prompt,
        )
        return json.loads(response.text)
    except Exception as e:
        logging.error(f"Помилка аналізу Gemini після показу результатів: {e}")
        return None