from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from pydantic import ValidationError

from app.diagram_review import DiagramReview, DiagramReviewer, DiagramSnapshot
from app.errors import AppError


def snapshot():
    return DiagramSnapshot(
        brief="Deliver jobs reliably.",
        nodes=[{"id": "queue", "type": "queue"}],
        edges=[],
    )


def test_rejects_dangling_connections():
    with pytest.raises(ValidationError):
        DiagramSnapshot(
            brief="Deliver jobs reliably.",
            nodes=[{"id": "queue", "type": "queue"}],
            edges=[{"id": "e", "from": "queue", "to": "missing"}],
        )


@pytest.mark.asyncio
async def test_reviews_sparse_graph_and_checks_model_targets():
    grading = SimpleNamespace(
        supabase=SimpleNamespace(
            validate_session=AsyncMock(return_value=SimpleNamespace(user_id="user"))
        ),
        settings=SimpleNamespace(ai_context_max_chars=10000),
        model_for=Mock(return_value="model"),
        current_limit=Mock(return_value=None),
        generate=AsyncMock(return_value=DiagramReview(findings=[])),
    )
    reviewer = DiagramReviewer(grading)
    assert (await reviewer.review(snapshot(), "token")).findings == []
    grading.generate.return_value = DiagramReview(
        findings=[
            {
                "impact": "Jobs can be lost.",
                "next_step": "Add a failure path.",
                "target": {"kind": "node", "id": "missing"},
            }
        ]
    )
    with pytest.raises(AppError) as error:
        await reviewer.review(snapshot(), "token")
    assert error.value.code == "invalid_model_response"
    grading.generate.side_effect = AppError(503, "provider_unavailable", "Unavailable")
    with pytest.raises(AppError) as error:
        await reviewer.review(snapshot(), "token")
    assert error.value.code == "provider_unavailable"
