"""Транскрибация голосовых через faster-whisper (загружается лениво)."""
from __future__ import annotations

import asyncio
import logging
import os
import tempfile
from io import BytesIO

from aiogram import Bot

from app import config

logger = logging.getLogger(__name__)


class Transcriber:
    def __init__(self) -> None:
        self._model = None

    def _model_instance(self):
        if self._model is None:
            from faster_whisper import WhisperModel

            logger.info("Загружаю STT-модель %s", config.STT_MODEL)
            self._model = WhisperModel(
                config.STT_MODEL,
                device=config.STT_DEVICE,
                compute_type=config.STT_COMPUTE_TYPE,
            )
        return self._model

    def transcribe(self, audio: bytes) -> str:
        model = self._model_instance()
        fd, path = tempfile.mkstemp(suffix=".ogg")
        try:
            with os.fdopen(fd, "wb") as file:
                file.write(audio)
            segments, _ = model.transcribe(
                path,
                language=config.STT_LANGUAGE,
                vad_filter=True,
            )
            return " ".join(segment.text.strip() for segment in segments).strip()
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass


transcriber = Transcriber()


async def transcribe_voice(bot: Bot, voice) -> str:
    buffer = BytesIO()
    await bot.download(voice, destination=buffer)
    return await asyncio.to_thread(transcriber.transcribe, buffer.getvalue())
