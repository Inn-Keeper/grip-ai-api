"""Scoring is computed here, never taken from the model."""

import pytest

from app.schemas import SECTION_IDS, GradeSuggestion, SectionGrade
from app.service import divergence_from, score_from_verdicts


def suggestion(*verdicts: str) -> GradeSuggestion:
    sections = [
        SectionGrade(
            section=section,
            verdict=verdict,
            evidence="" if verdict == "missing" else "quoted",
            gap="And then?",
        )
        for section, verdict in zip(SECTION_IDS, verdicts, strict=True)
    ]
    return GradeSuggestion(sections=sections, hardest_followup="Why that key?")


# covered 100, thin 50, missing 0, averaged over the six sections.
@pytest.mark.parametrize(
    ("verdicts", "score"),
    [
        (["covered"] * 6, 100),
        (["missing"] * 6, 0),
        (["thin"] * 6, 50),
        (["covered"] * 3 + ["thin"] * 2 + ["missing"], 67),
        # One strong section cannot carry the rest.
        (["covered"] + ["missing"] * 5, 17),
    ],
)
def test_score_from_verdicts(verdicts, score):
    assert score_from_verdicts(suggestion(*verdicts)) == score


class TestDivergence:
    def test_overconfidence_is_positive(self):
        # Rated 5/5 (100) against a graded 50.
        assert divergence_from(5, 50) == 50

    def test_agreement_is_zero(self):
        assert divergence_from(3, 60) == 0

    def test_underconfidence_is_reported_not_clamped(self):
        assert divergence_from(2, 80) == -40

    def test_no_self_rating_means_no_divergence(self):
        assert divergence_from(None, 80) is None
