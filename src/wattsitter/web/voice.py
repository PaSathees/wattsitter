"""/voice: one sentence of a reply in the hub's voice (ADR-015), as WAV audio for the
page to play. The page sends a reply a sentence at a time and plays each while it fetches
the next. Any answer but audio, and the page reads on in the phone's own voice."""

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response

from wattsitter import config, voice
from wattsitter.web.deps import Field, Secret, Tok, require
from wattsitter.web.login import Owner

router = APIRouter(dependencies=[Owner])  # behind the login, like every chat


@router.post("/voice")
def read_aloud(tok: Tok, text: Field, key: Secret) -> Response:
    require(key, tok, "voice")
    if not (where := config.voice()):
        raise HTTPException(404, "The hub has no voice: WATTSITTER_VOICE is not set.")
    try:
        audio = voice.speak(where, text)
    except ValueError as err:
        raise HTTPException(422, str(err)) from None
    except voice.Unavailable:
        raise HTTPException(503, "The hub's voice is not answering.") from None
    return Response(audio, media_type="audio/wav", headers={"Cache-Control": "no-store"})
