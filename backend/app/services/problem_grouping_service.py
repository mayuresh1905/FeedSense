"""AI-backed multi-problem grouping for Duplicate Detection only."""

from __future__ import annotations

import logging
from dataclasses import asdict

from sqlalchemy import func
from sqlalchemy.orm import Session

from ai.problem_understanding import (
    Extraction,
    ModelUnavailable,
    Problem,
    PROMPT_VERSION,
    extract_problems,
    judge_problems_batch,
    rank_candidates,
    MODEL_TAG,
)
from app.models import Feedback, FeedbackGroupMembership, FeedbackProblemAnalysis, SimilarGroup

logger = logging.getLogger(__name__)


def _problem_records(analysis: FeedbackProblemAnalysis) -> list[Problem]:
    result: list[Problem] = []
    if not isinstance(analysis.problems_json, list):
        return result
    for row in analysis.problems_json:
        if not isinstance(row, dict):
            continue
        name, description, evidence = row.get("name"), row.get("description"), row.get("evidence")
        if all(isinstance(value, str) and value.strip() for value in (name, description, evidence)):
            result.append(Problem(name.strip(), description.strip(), evidence.strip()))
    return result


def _save_analysis(db: Session, feedback: Feedback, extraction: Extraction) -> FeedbackProblemAnalysis:
    row = db.query(FeedbackProblemAnalysis).filter(
        FeedbackProblemAnalysis.feedback_id == feedback.id,
    ).with_for_update().first()
    serialized = [asdict(problem) for problem in extraction.problems]
    if row is None:
        row = FeedbackProblemAnalysis(
            feedback_id=feedback.id,
            business_id=feedback.business_id,
            model_tag=MODEL_TAG,
            prompt_version=PROMPT_VERSION,
            analysis_status=extraction.status,
            problems_json=serialized,
        )
        db.add(row)
    else:
        row.model_tag = MODEL_TAG
        row.prompt_version = PROMPT_VERSION
        row.analysis_status = extraction.status
        row.problems_json = serialized
    db.flush()
    return row


def _load_or_extract(db: Session, feedback: Feedback) -> list[Problem] | None:
    analysis = db.query(FeedbackProblemAnalysis).filter(
        FeedbackProblemAnalysis.feedback_id == feedback.id,
        FeedbackProblemAnalysis.business_id == feedback.business_id,
        FeedbackProblemAnalysis.model_tag == MODEL_TAG,
        FeedbackProblemAnalysis.prompt_version == PROMPT_VERSION,
    ).first()
    if analysis is not None:
        return _problem_records(analysis)
    try:
        extraction = extract_problems(feedback.message)
    except ModelUnavailable:
        logger.warning("Local problem model unavailable while analyzing feedback %s", feedback.id)
        return None
    _save_analysis(db, feedback, extraction)
    return list(extraction.problems)


def _existing_group_problems(db: Session, business_id: int) -> list[tuple[int, int, Problem]] | None:
    """Read existing DD memberships only; never union the legacy FK into this query."""
    rows = db.query(FeedbackGroupMembership, Feedback).join(
        Feedback, Feedback.id == FeedbackGroupMembership.feedback_id,
    ).filter(
        FeedbackGroupMembership.business_id == business_id,
        Feedback.business_id == business_id,
    ).order_by(FeedbackGroupMembership.similar_group_id, Feedback.id).all()
    feedback_by_id = {feedback.id: feedback for _, feedback in rows}
    analyses = db.query(FeedbackProblemAnalysis).filter(
        FeedbackProblemAnalysis.business_id == business_id,
        FeedbackProblemAnalysis.feedback_id.in_(feedback_by_id) if feedback_by_id else FeedbackProblemAnalysis.feedback_id == -1,
        FeedbackProblemAnalysis.model_tag == MODEL_TAG,
    ).all()
    analysis_by_id = {analysis.feedback_id: analysis for analysis in analyses}

    gathered: list[tuple[int, int, Problem]] = []
    seen: set[tuple[int, int, int]] = set()
    for membership, feedback in rows:
        analysis = analysis_by_id.get(feedback.id)
        if analysis is None:
            # Do not reprocess historical feedback during an incoming match.
            # Without a previously stored analysis, fail closed rather than
            # guessing or silently creating a potentially duplicate group.
            logger.warning("Historical feedback %s has no stored problem analysis", feedback.id)
            return None
        if analysis.analysis_status == "insufficient":
            # Treat an explicit NULL analysis as having no problem, even if a
            # malformed/stale row happens to contain a nonempty JSON payload.
            continue
        problems = _problem_records(analysis)
        if not problems:
            # NULL/insufficient analyses are intentionally excluded from
            # candidate retrieval. They cannot match, block, or seed a group.
            continue
        indexes = membership.problem_indexes_json
        if not isinstance(indexes, list):
            indexes = [membership.problem_index]
        # Legacy index 0 means the old one-group assignment had no problem
        # index. Its extracted text may be considered for comparison, but this
        # read does not change that historical membership or group assignment.
        ai_indexes = [value - 1 for value in indexes if isinstance(value, int) and value > 0]
        selected = ai_indexes if ai_indexes else (range(len(problems)) if 0 in indexes else [])
        for problem_index in selected:
            if problem_index < 0 or problem_index >= len(problems):
                continue
            key = (membership.similar_group_id, feedback.id, problem_index)
            if key not in seen:
                seen.add(key)
                gathered.append((membership.similar_group_id, feedback.id, problems[problem_index]))
    return gathered


def _add_membership(db: Session, item: Feedback, group_id: int, indexes: list[int]) -> None:
    """Idempotently reuse a feedback/group row and record all matched issue indexes."""
    row = db.query(FeedbackGroupMembership).filter(
        FeedbackGroupMembership.feedback_id == item.id,
        FeedbackGroupMembership.similar_group_id == group_id,
        FeedbackGroupMembership.business_id == item.business_id,
    ).with_for_update().first()
    normalized_indexes = sorted({index for index in indexes if index > 0})
    if row is None:
        row = FeedbackGroupMembership(
            feedback_id=item.id,
            similar_group_id=group_id,
            business_id=item.business_id,
            problem_index=normalized_indexes[0] if normalized_indexes else 0,
            problem_indexes_json=normalized_indexes,
        )
        db.add(row)
    else:
        stored = row.problem_indexes_json if isinstance(row.problem_indexes_json, list) else []
        row.problem_indexes_json = sorted(set(stored) | set(normalized_indexes))
        # A legacy scalar zero remains a legacy marker. New indexes are kept in
        # problem_indexes_json so repeated AI matches cannot create a second row.
        if row.problem_index != 0 and normalized_indexes:
            row.problem_index = min(row.problem_indexes_json)


def assign_ai_problem_memberships(db: Session, item: Feedback) -> tuple[str, int | None]:
    """Extract all issues and assign only high-confidence, independently judged matches.

    Returns the legacy primary group id for API/Action compatibility plus an
    aggregate MATCH/NEW_GROUP/UNCERTAIN status. similar_group_id remains the
    pre-existing single primary relation; Duplicate Detection reads the junction.
    """
    try:
        extraction = extract_problems(item.message)
    except ModelUnavailable:
        logger.warning("Local problem model unavailable for incoming feedback %s", item.id)
        return "UNCERTAIN", None
    _save_analysis(db, item, extraction)
    if not extraction.problems:
        return "UNCERTAIN", None

    historical = _existing_group_problems(db, item.business_id)
    if historical is None:
        return "UNCERTAIN", None

    group_rows = db.query(SimilarGroup).filter(SimilarGroup.business_id == item.business_id).all()
    valid_group_ids = {group.id for group in group_rows}
    historical = [row for row in historical if row[0] in valid_group_ids]

    assignment_by_group: dict[int, list[int]] = {}
    created_group_ids: list[int] = []
    had_existing_match = False
    uncertain_issues = 0

    for problem_index, problem in enumerate(extraction.problems, start=1):
        if not historical:
            group = _create_problem_group(db, item, problem)
            created_group_ids.append(group.id)
            assignment_by_group.setdefault(group.id, []).append(problem_index)
            continue

        try:
            ranked = rank_candidates(problem, [candidate for _, _, candidate in historical])
        except Exception as exc:
            logger.warning("SBERT candidate ranking unavailable for feedback %s: %s", item.id, exc)
            uncertain_issues += 1
            continue

        ranked_historical = [historical[candidate_index] for candidate_index, _similarity in ranked]
        try:
            pair_judgments = judge_problems_batch([
                (problem, candidate) for _group_id, _feedback_id, candidate in ranked_historical
            ])
        except ModelUnavailable:
            uncertain_issues += 1
            continue
        judgments = [
            (group_id, feedback_id, judgment.relation, judgment.confidence)
            for (group_id, feedback_id, _candidate), judgment in zip(ranked_historical, pair_judgments)
        ]

        same_groups = {
            group_id for group_id, _, relation, confidence in judgments
            if relation == "SAME" and confidence == "HIGH"
        }
        unresolved_groups = {
            group_id for group_id, _, relation, confidence in judgments
            if relation == "UNCERTAIN" or confidence != "HIGH"
        }
        if len(same_groups) == 1 and not unresolved_groups:
            group_id = next(iter(same_groups))
            assignment_by_group.setdefault(group_id, []).append(problem_index)
            had_existing_match = True
        elif same_groups or unresolved_groups:
            uncertain_issues += 1
        else:
            # Create only after every existing problem has an explicit,
            # high-confidence different-issue judgment.
            if all(relation in {"RELATED_DIFFERENT", "UNRELATED"} and confidence == "HIGH"
                   for _, _, relation, confidence in judgments):
                group = _create_problem_group(db, item, problem)
                created_group_ids.append(group.id)
                assignment_by_group.setdefault(group.id, []).append(problem_index)
            else:
                uncertain_issues += 1

    for group_id, indexes in assignment_by_group.items():
        _add_membership(db, item, group_id, indexes)
        if group_id in created_group_ids:
            # SessionLocal disables autoflush, so make the pending membership
            # visible to the aggregate before storing the new group's count.
            db.flush()
            count = db.query(func.count(func.distinct(FeedbackGroupMembership.feedback_id))).filter(
                FeedbackGroupMembership.business_id == item.business_id,
                FeedbackGroupMembership.similar_group_id == group_id,
            ).scalar() or 0
            created = db.query(SimilarGroup).filter(SimilarGroup.id == group_id).one()
            created.occurrence_count = int(count)

    db.flush()
    primary_group_id = next(iter(assignment_by_group), None)
    if uncertain_issues:
        status = "MATCH" if had_existing_match else "NEW_GROUP" if created_group_ids else "UNCERTAIN"
    else:
        status = "MATCH" if had_existing_match else "NEW_GROUP"
    return status, primary_group_id


def _create_problem_group(db: Session, item: Feedback, problem: Problem) -> SimilarGroup:
    group = SimilarGroup(
        business_id=item.business_id,
        title=problem.name[:200],
        representative_text=problem.description,
        category=item.category,
        occurrence_count=0,
    )
    db.add(group)
    db.flush()
    return group
