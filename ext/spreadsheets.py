import logging
from collections import defaultdict
from datetime import datetime

import gspread
from gspread_pandas import Spread, Client
from google.oauth2.service_account import Credentials


_SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive"
]

google_creds = Credentials.from_service_account_file('./ai-realtor-task-44b339ed1eec.json', scopes=_SCOPES)
sheets_client = Client(creds=google_creds)

spreadsheet = Spread('ai_rieltor Oleksandr', client=sheets_client)
xlsx_data = {}
for ws in spreadsheet.sheets:
    xlsx_data[ws.title] = spreadsheet.sheet_to_df(sheet=ws.title, header_rows=1, index=0)

WELCOME_MESSAGES = xlsx_data['welcome_messages']['message'].tolist()
DISTRICTS = xlsx_data['districts'].to_dict('records')
MICRODISTRICTS = xlsx_data['microdistricts'].to_dict('records')

_QUESTIONS_RAW = xlsx_data['questions'].to_dict('records')
_OBJECTIONS_RAW = xlsx_data['objections'].to_dict('records')
_REACTIONS_RAW = xlsx_data['reactions'].to_dict('records')

QUESTIONS = defaultdict(list)
OBJECTIONS = defaultdict(list)
REACTIONS = defaultdict(list)


for item in sorted(_QUESTIONS_RAW, key=lambda x: x['order']):
    QUESTIONS[item['key']].append(item['text'])

for item in _OBJECTIONS_RAW:
    OBJECTIONS[item['trigger']].append(item['response'])

for item in _REACTIONS_RAW:
    REACTIONS[item['trigger']].append(item['response'])


def add_view_record(tg_id: int, name: str, phone: str, object_id: int) -> None:
    try:
        worksheet = sheets_client.open('ai_rieltor Oleksandr').worksheet('views')
        worksheet.append_row([
            tg_id,
            name,
            phone,
            object_id,
            datetime.now().isoformat(timespec='seconds'),
        ])
    except gspread.exceptions.SpreadsheetNotFound:
        logging.error('Не знайдено таблицю Google Sheets: ai_rieltor Oleksandr')
    except gspread.exceptions.WorksheetNotFound:
        logging.error('Не знайдено аркуш "views" у таблиці Google Sheets')
    except Exception as e:
        logging.exception(f"An unexpected error occurred: {e}")

