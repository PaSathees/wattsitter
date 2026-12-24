"""/hear: a clip recorded on the page, back as words for the message box (ADR-016). The
clip is held in memory only while it is heard, and never saved."""

from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response

from wattsitter import config, hear
from wattsitter.web.deps import Cfg, Secret, require
from wattsitter.web.login import Owner

router = APIRouter(dependencies=[Owner])  # behind the login, like every chat


async def _clip(request: Request) -> bytes:
    """The clip as sent, read only up to the limit: a huge one cannot fill the memory. It is
    the whole body, not a form's file, which would be read to the end first."""
    clip = bytearray()
    async for piece in request.stream():
        clip += piece
        if len(clip) > hear.CLIP_MAX:
            raise HTTPException(413, "That recording is too long.")
    return bytes(clip)


@router.post("/hear")
async def words(request: Request, cfg: Cfg, key: Secret,
                x_tok: Annotated[str, Header()] = "") -> Response:  # fmt: skip
    require(key, x_tok, "hear")
    if not (where := config.ears()):
        raise HTTPException(404, "The hub has no ears: WATTSITTER_EARS is not set.")
    clip = await _clip(request)
    names = [config.device(cfg, p).name for p in cfg.plugs]
    try:
        text = await run_in_threadpool(hear.listen, where, clip, names)
    except ValueError as err:
        raise HTTPException(422, str(err)) from None
    except hear.Unavailable:
        raise HTTPException(503, "The hub's ears are not answering.") from None
    return JSONResponse({"text": text}, headers={"Cache-Control": "no-store"})
