from tests.app import app

broker = app.make("broker")


@broker.task
async def generate_lexeme_audio(lexeme_id: int) -> None:
    return None
