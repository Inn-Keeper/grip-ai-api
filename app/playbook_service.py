"""First-run playbook generation. Nothing is stored or logged except counts;
the web app saves the stories and scenario itself."""

import hashlib
import json
import logging
from app.daily_cap import DailyCap, Gate
from app.errors import AppError
from app.playbook_prompt import PLAYBOOK_PROMPT
from app.playbook_schemas import ModelPlaybook, PlaybookRequest, validate_playbook
from app.service import GradeCache, GradeService

log = logging.getLogger(__name__)

CACHE_SIZE = 128


class PlaybookService:
    """Shares the grading service's provider, auth and quota memory.

    ponytail: cap, slots and cache are per process memory; move counters to
    Supabase if the API runs on more than one instance.
    """

    def __init__(self, grading: GradeService) -> None:
        self.grading = grading
        self.cache = GradeCache(CACHE_SIZE)
        self.gate = Gate(
            grading.settings.ai_max_concurrent,
            DailyCap(
                grading.settings.ai_playbook_daily_cap,
                "playbook_daily_limit",
                "You've generated today's battle plans. Try again tomorrow.",
                lambda: grading.clock(),
            ),
            "Grip is busy writing other battle plans. Try again shortly.",
        )

    async def generate(
        self, payload: PlaybookRequest, token: str | None, request_id: str
    ) -> ModelPlaybook:
        if not token:
            raise AppError(401, "authentication_required", "Authentication required.")
        session = await self.grading.supabase.validate_session(token)

        model = self.grading.model_for(session.user_id, "general")
        key = self._key(session.user_id, model, payload)
        cached = self.cache.get(key)
        if cached is not None:
            log.info("playbook %s: cache hit", request_id)
            return cached

        limit = self.grading.current_limit(model)
        if limit is not None:
            raise limit

        try:
            result = await self.gate.run(
                session.user_id,
                lambda: self.grading.call_model(
                    model, PLAYBOOK_PROMPT, payload.model_dump(), ModelPlaybook
                ),
            )
        except AppError as error:
            self.grading.remember(error, model)
            log.info("playbook %s: %s", request_id, error.code)
            raise
        playbook = result.value
        try:
            validate_playbook(playbook, payload.competencies, payload.node_types)
        except AppError as error:
            log.info("playbook %s: %s", request_id, error.code)
            raise
        self.cache.put(key, playbook)
        log.info(
            "playbook %s: %d stories, %d checks",
            request_id,
            len(playbook.stories),
            len(playbook.scenario.checks),
        )
        return playbook

    @staticmethod
    def _key(user_id: str, model: str, payload: PlaybookRequest) -> str:
        material = json.dumps(
            [user_id, model, PLAYBOOK_PROMPT, payload.model_dump()], sort_keys=True
        )
        return hashlib.sha256(material.encode()).hexdigest()
