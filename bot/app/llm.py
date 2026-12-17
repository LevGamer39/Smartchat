"""LLM через Ollama: классификатор и извлечение карточки (JSON-only)."""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field

import httpx

from app import config

logger = logging.getLogger(__name__)


class LLMError(RuntimeError):
    pass


@dataclass
class Classification:
    is_task: bool
    is_self_task: bool
    confidence: float
    reason: str = ""


@dataclass
class Extraction:
    title: str | None = None
    description: str | None = None
    executor_username: str | None = None
    deadline_iso: str | None = None
    expected_result: str | None = None
    confidence: float = 0.0
    missing_fields: list[str] = field(default_factory=list)
    clarification_question: str | None = None


@dataclass
class BlockerVerdict:
    has_blocker: bool
    reason: str = ""
    confidence: float = 0.0
    is_submission: bool = False


@dataclass
class ExtensionVerdict:
    has_request: bool
    deadline_iso: str | None = None
    reason: str = ""
    confidence: float = 0.0


@dataclass
class AcceptanceCheck:
    matches: bool
    confidence: float = 0.0
    summary: str = ""
    gaps: list[str] = field(default_factory=list)


CLASSIFIER_PROMPT = """Ты — классификатор рабочих сообщений в Telegram.
Верни строго JSON: {"is_task": bool, "is_self_task": bool, "confidence": 0..1, "reason": str}.
is_task — есть работа с результатом и/или сроком: «сделай», «подготовь», «скинь», «проверь», «согласую», «перезвоню».
is_self_task — автор говорит о своей работе от первого лица («я сделаю», «согласую», «перезвоню», «скину сам») или «напомни мне».
Болтовня, приветствия, вопросы без работы — is_task=false.
Примеры:
«Согласую бюджет с партнёром до 14:00» → {"is_task": true, "is_self_task": true}
«Я сам перезвоню Олегу завтра» → {"is_task": true, "is_self_task": true}
«Саша @sasha, подготовь прайс до завтра» → {"is_task": true, "is_self_task": false}
«Привет, как дела?» → {"is_task": false, "is_self_task": false}"""

EXTRACTOR_PROMPT = """Ты — ассистент руководителя. Извлеки поручение из текста и контекста.
Верни строго JSON с полями:
title, description, executor_username (только @username из текста без @, не имя; иначе null),
deadline_iso (ISO 8601 со смещением {timezone} или null), expected_result (критерий приёмки или null),
confidence (0..1), missing_fields (список строк), clarification_question (строка или null).
Если автор говорит о себе («я сделаю», «согласую»), executor_username=null — исполнитель сам автор.
Не выдумывай срок и исполнителя. Если непонятно — перечисли в missing_fields.
Относительные сроки («сегодня», «завтра», «до пятницы») считай от {now_iso}, дедлайн всегда в будущем.
Текущее время: {now_iso}. Часовой пояс: {timezone}."""

BLOCKER_PROMPT = """Определи по ответу сотрудника две вещи.
has_blocker — есть признаки паузы/препятствия (жду, не ответили, нет доступа, застрял, не прислали и т.п.).
is_submission — сотрудник сообщает, что результат готов/сдан (готово, сделал, скинул, отправил, прислал, ссылка на файл и т.п.).
Верни JSON: {"has_blocker": bool, "is_submission": bool, "reason": str, "confidence": 0..1}.
Препятствие важнее нажатой кнопки «Всё по плану»."""

ACCEPTANCE_PROMPT = """Сравни ожидаемый результат и присланный. Верни JSON:
{"matches": bool, "confidence": 0..1, "summary": str, "gaps": [str]}."""

EXTENSION_PROMPT = """Определи, просит ли сотрудник перенести срок задачи
(«не успею», «сдвинь на завтра», «давай на пятницу», «перенеси на 12:00» и т.п.).
Верни JSON: {{"has_request": bool, "deadline_iso": str|null, "reason": str, "confidence": 0..1}}.
deadline_iso — новый срок в ISO 8601 со смещением {timezone} (относительные даты считай от {now_iso}).
Если срок не назван — deadline_iso=null. reason — краткая причина переноса, если есть."""

COMBINED_PROMPT = """Ты — ассистент руководителя. Проанализируй сообщение и верни строго JSON:
{{"is_task": bool, "is_self_task": bool, "confidence": 0..1, "reason": str,
"title": str|null, "description": str|null, "executor_username": str|null,
"deadline_iso": str|null, "expected_result": str|null,
"missing_fields": [str], "clarification_question": str|null}}.
is_task — есть работа с результатом и/или сроком: «сделай», «подготовь», «скинь», «проверь», «согласую», «перезвоню».
is_self_task — автор говорит о своей работе от первого лица («я сделаю», «согласую», «перезвоню», «скину сам») или «напомни мне».
Болтовня, приветствия, вопросы без работы — is_task=false, is_self_task=false, остальные поля null/пустые.
Примеры:
«Согласую бюджет с партнёром до 14:00» → is_task=true, is_self_task=true, executor_username=null
«Я сам перезвоню Олегу завтра» → is_task=true, is_self_task=true, executor_username=null
«Саша @sasha, подготовь прайс до завтра» → is_task=true, is_self_task=false, executor_username="sasha"
«Привет, как дела?» → is_task=false, is_self_task=false
executor_username — только @username из текста без @, не имя; иначе null.
deadline_iso — ISO 8601 со смещением {timezone} или null; относительные сроки («сегодня», «завтра», «до пятницы») считай от {now_iso}, дедлайн всегда в будущем.
expected_result — критерий приёмки или null. Не выдумывай срок и исполнителя. Если непонятно — перечисли в missing_fields.
Если автор говорит о себе («я сделаю», «согласую»), executor_username=null.
Текущее время: {now_iso}. Часовой пояс: {timezone}."""


def _parse_json(raw: str) -> dict:
    text = raw.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:]
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1 or end < start:
        raise LLMError(f"LLM вернул не JSON: {raw[:200]!r}")
    try:
        data = json.loads(text[start:end + 1])
    except json.JSONDecodeError as exc:
        raise LLMError(f"LLM вернул битый JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise LLMError("LLM вернул JSON не-объект")
    return data


def _as_bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "да"}
    return bool(value)


def _as_float(value: object, default: float = 0.0) -> float:
    try:
        return max(0.0, min(1.0, float(value)))
    except (TypeError, ValueError):
        return default


def _as_str(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _as_list(value: object) -> list[str]:
    if not isinstance(value, (list, tuple)):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


class OllamaLLM:
    def __init__(self, base_url: str | None = None, model: str | None = None):
        self.base_url = (base_url or config.OLLAMA_URL or "").rstrip("/")
        self.model = model or config.OLLAMA_MODEL

    async def _chat_json(self, system: str, user: str, num_predict: int = 512) -> dict:
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "stream": False,
            "format": "json",
            # Qwen3 без этого тратит num_predict на reasoning и ломает JSON.
            "think": False,
            "options": {"temperature": 0.1, "num_predict": num_predict},
        }
        try:
            async with httpx.AsyncClient(timeout=90.0) as client:
                response = await client.post(f"{self.base_url}/api/chat", json=payload)
                response.raise_for_status()
                data = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise LLMError(f"Ollama недоступна: {exc}") from exc
        try:
            content = data["message"]["content"]
        except (KeyError, TypeError) as exc:
            raise LLMError("Ollama вернула неожиданный ответ") from exc
        return _parse_json(content)

    async def classify(self, text: str, context: str = "") -> Classification:
        user = f"Контекст переписки:\n{context or '—'}\n\nСообщение:\n{text}"
        data = await self._chat_json(CLASSIFIER_PROMPT, user, num_predict=128)
        return Classification(
            is_task=_as_bool(data.get("is_task")),
            is_self_task=_as_bool(data.get("is_self_task")),
            confidence=_as_float(data.get("confidence")),
            reason=_as_str(data.get("reason")) or "",
        )

    async def classify_and_extract(
        self, text: str, context: str, now_iso: str
    ) -> tuple[Classification, Extraction]:
        """Один вызов LLM вместо двух: классификация + извлечение полей."""
        system = COMBINED_PROMPT.format(
            now_iso=now_iso, timezone=config.BOT_TIMEZONE
        )
        user = f"Контекст переписки:\n{context or '—'}\n\nНовое сообщение:\n{text}"
        data = await self._chat_json(system, user, num_predict=384)
        classification = Classification(
            is_task=_as_bool(data.get("is_task")),
            is_self_task=_as_bool(data.get("is_self_task")),
            confidence=_as_float(data.get("confidence")),
            reason=_as_str(data.get("reason")) or "",
        )
        extraction = Extraction(
            title=_as_str(data.get("title")),
            description=_as_str(data.get("description")),
            executor_username=_as_str(
                data.get("executor_username") or data.get("executor")
            ),
            deadline_iso=_as_str(data.get("deadline_iso") or data.get("deadline")),
            expected_result=_as_str(data.get("expected_result")),
            confidence=_as_float(data.get("confidence")),
            missing_fields=_as_list(data.get("missing_fields")),
            clarification_question=_as_str(data.get("clarification_question")),
        )
        return classification, extraction

    async def extract(self, text: str, context: str, now_iso: str) -> Extraction:
        system = EXTRACTOR_PROMPT.format(
            now_iso=now_iso,
            timezone=config.BOT_TIMEZONE,
        )
        user = f"Контекст переписки:\n{context or '—'}\n\nНовое сообщение:\n{text}"
        data = await self._chat_json(system, user)
        return Extraction(
            title=_as_str(data.get("title")),
            description=_as_str(data.get("description")),
            executor_username=_as_str(
                data.get("executor_username") or data.get("executor")
            ),
            deadline_iso=_as_str(data.get("deadline_iso") or data.get("deadline")),
            expected_result=_as_str(data.get("expected_result")),
            confidence=_as_float(data.get("confidence")),
            missing_fields=_as_list(data.get("missing_fields")),
            clarification_question=_as_str(data.get("clarification_question")),
        )

    async def detect_blocker(self, text: str) -> BlockerVerdict:
        data = await self._chat_json(BLOCKER_PROMPT, text, num_predict=128)
        return BlockerVerdict(
            has_blocker=_as_bool(data.get("has_blocker")),
            reason=_as_str(data.get("reason")) or "",
            confidence=_as_float(data.get("confidence")),
            is_submission=_as_bool(data.get("is_submission")),
        )

    async def detect_extension(self, text: str, now_iso: str) -> ExtensionVerdict:
        system = EXTENSION_PROMPT.format(
            now_iso=now_iso, timezone=config.BOT_TIMEZONE
        )
        data = await self._chat_json(system, text, num_predict=128)
        return ExtensionVerdict(
            has_request=_as_bool(data.get("has_request")),
            deadline_iso=_as_str(data.get("deadline_iso") or data.get("deadline")),
            reason=_as_str(data.get("reason")) or "",
            confidence=_as_float(data.get("confidence")),
        )

    async def check_acceptance(self, expected: str, submitted: str) -> AcceptanceCheck:
        user = f"Ожидали:\n{expected}\n\nПрислали:\n{submitted}"
        data = await self._chat_json(ACCEPTANCE_PROMPT, user, num_predict=256)
        return AcceptanceCheck(
            matches=_as_bool(data.get("matches")),
            confidence=_as_float(data.get("confidence")),
            summary=_as_str(data.get("summary")) or "",
            gaps=_as_list(data.get("gaps")),
        )


llm = OllamaLLM()
