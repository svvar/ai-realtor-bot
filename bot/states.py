from aiogram.fsm.state import StatesGroup, State

class DialogStates(StatesGroup):
    collecting = State()
    sharing_contact = State()
    further_conversation = State()
