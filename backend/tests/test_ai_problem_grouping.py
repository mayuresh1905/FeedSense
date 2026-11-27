from __future__ import annotations

import unittest
from dataclasses import asdict
from datetime import datetime
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from ai.problem_understanding import (
    MODEL_TAG, PROMPT_VERSION, Extraction, PairJudgment, Problem, _apply_review, extract_problems,
    extract_problems_batch, judge_problems_batch,
)
from app.database import Base
from app.models import (
    Business,
    Feedback,
    FeedbackGroupMembership,
    FeedbackProblemAnalysis,
    SimilarGroup,
)
from app.services.problem_grouping_service import _add_membership, assign_ai_problem_memberships


class AiProblemGroupingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = create_engine("sqlite://")
        Base.metadata.create_all(cls.engine)
        cls.Session = sessionmaker(bind=cls.engine, autoflush=False, autocommit=False)

    @classmethod
    def tearDownClass(cls):
        Base.metadata.drop_all(cls.engine)
        cls.engine.dispose()

    def setUp(self):
        Base.metadata.drop_all(self.engine)
        Base.metadata.create_all(self.engine)
        self.db = self.Session()
        business = Business(id=901, name="isolated")
        self.db.add(business)
        self.db.flush()
        self.group = SimilarGroup(
            id=901, business_id=901, title="Generated problem", representative_text="late delivery",
            category="Other", occurrence_count=1,
        )
        self.db.add(self.group)
        self.db.flush()
        self.historical = Feedback(
            id=901, business_id=901, customer_name="historic", message="The Food Delivery is not done in time.",
            submitted_at=datetime(2026, 1, 1), similar_group_id=901, status="new",
        )
        self.db.add(self.historical)
        self.db.add(FeedbackGroupMembership(
            feedback_id=901, similar_group_id=901, business_id=901,
            problem_index=0, problem_indexes_json=[0],
        ))
        self.db.add(FeedbackProblemAnalysis(
            feedback_id=901, business_id=901, model_tag=MODEL_TAG, prompt_version=PROMPT_VERSION,
            analysis_status="identified",
            problems_json=[asdict(Problem("Late Delivery", "Delivery arrived late", "not done in time"))],
        ))
        self.db.flush()
        self.incoming = Feedback(
            id=902, business_id=901, customer_name="incoming",
            message="The food arrived late and packaging was damaged.",
            submitted_at=datetime(2026, 1, 2), status="new",
        )
        self.db.add(self.incoming)
        self.db.flush()

    def tearDown(self):
        self.db.close()

    def test_unlimited_extraction_count_and_grounded_evidence(self):
        text = "One, two, three, four, five issues."
        rows = [
            {"name": f"Problem {i}", "description": f"Issue {i}", "evidence": word}
            for i, word in enumerate(("One", "two", "three", "four", "five"), start=1)
        ]
        def extraction_and_review(prompt):
            if prompt.startswith("You are an independent reviewer"):
                return {
                    "feedback_specificity": "specific", "decision": "supported",
                    "supported_problem_indexes": [1, 2, 3, 4, 5],
                    "specificity_evidence": [
                        {"index": index, "quote": word}
                        for index, word in enumerate(("One", "two", "three", "four", "five"), start=1)
                    ],
                }
            if prompt.startswith("You are a strict completeness and specificity auditor"):
                return {"status": "identified", "problems": rows}
            return {"status": "identified", "problems": rows}

        extraction = extract_problems(text, model_call=extraction_and_review)
        self.assertEqual(len(extraction.problems), 5)
        invalid = extract_problems(text, model_call=lambda _prompt: {
            "status": "identified", "problems": [{"name": "Invented", "description": "Not stated", "evidence": "something else"}],
        })
        self.assertEqual(invalid.status, "insufficient")
        self.assertEqual(invalid.problems, ())

    def test_vague_feedback_is_null_even_when_qwen_proposes_a_broad_problem(self):
        examples = (
            ("Something was wrong with my order.", "Order issue"),
            ("The food was not good.", "Poor food quality"),
            ("I am not satisfied.", "Customer dissatisfaction"),
            ("There was an issue with the packaging.", "Packaging issue"),
        )
        for text, proposed_name in examples:
            with self.subTest(feedback=text):
                def extraction_and_review(prompt):
                    if prompt.startswith("You are an independent reviewer"):
                        self.assertIn("If another clause is vague, do not reject the clear candidate", prompt)
                        self.assertIn("does not say what the actual problem is", prompt)
                        return {"feedback_specificity": "vague", "decision": "insufficient", "supported_problem_indexes": [], "specificity_evidence": []}
                    if prompt.startswith("You are a strict completeness and specificity auditor"):
                        return {"status": "insufficient", "problems": []}
                    return {"status": "identified", "problems": [
                        {"name": proposed_name, "description": proposed_name, "evidence": text},
                    ]}

                result = extract_problems(text, model_call=extraction_and_review)
                self.assertEqual(result, Extraction("insufficient", ()))

    def test_completeness_audit_rejects_a_broad_problem_proposal(self):
        text = "There was an issue with the packaging."

        def extraction_and_review(prompt):
            if prompt.startswith("You are a strict completeness and specificity auditor"):
                self.assertIn("could several different defects fit the text equally well", prompt)
                return {"status": "insufficient", "problems": []}
            return {"status": "identified", "problems": [
                {"name": "Packaging issue", "description": "The packaging has a problem", "evidence": text},
            ]}

        result = extract_problems(text, model_call=extraction_and_review)
        self.assertEqual(result, Extraction("insufficient", ()))

    def test_completeness_audit_recovers_a_clear_problem_missed_in_initial_extraction(self):
        text = "The food arrived late and the packaging was damaged."
        late = {"name": "Late Delivery", "description": "Food arrived after expected time", "evidence": "food arrived late"}
        damage = {"name": "Damaged Packaging", "description": "Packaging was damaged", "evidence": "packaging was damaged"}

        def extraction_and_review(prompt):
            if prompt.startswith("You are a strict completeness and specificity auditor"):
                self.assertIn("including any that the proposed list missed", prompt)
                return {"status": "identified", "problems": [late, damage]}
            if prompt.startswith("You are an independent reviewer"):
                return {"feedback_specificity": "specific", "decision": "supported", "supported_problem_indexes": [1, 2],
                        "specificity_evidence": [
                            {"index": 1, "quote": "food arrived late"},
                            {"index": 2, "quote": "packaging was damaged"},
                        ]}
            return {"status": "partial", "problems": [damage]}

        result = extract_problems(text, model_call=extraction_and_review)
        self.assertEqual([problem.name for problem in result.problems], ["Late Delivery", "Damaged Packaging"])

    def test_reviewer_punctuation_case_and_whitespace_do_not_drop_exact_partial_overlap_problems(self):
        text = "The food arrived late and the packaging was damaged."
        rows = [
            {"name": "Food delivery delay", "description": "Food arrived late", "evidence": "The food arrived late"},
            {"name": "Damaged packaging", "description": "Packaging was damaged", "evidence": "the packaging was damaged"},
        ]

        def actual_stage_responses(prompt):
            if prompt.startswith("You are a strict completeness and specificity auditor"):
                return {"status": "identified", "problems": rows}
            if prompt.startswith("You are an independent reviewer"):
                return {
                    "feedback_specificity": "specific",
                    "decision": "supported",
                    "supported_problem_indexes": [1, 2],
                    "specificity_evidence": [
                        {"index": 1, "quote": "The food arrived late."},
                        {"index": 2, "quote": " THE packaging was   DAMAGED . "},
                    ],
                }
            return {"status": "identified", "problems": rows}

        result = extract_problems(text, model_call=actual_stage_responses)
        self.assertEqual([problem.name for problem in result.problems], ["Food delivery delay", "Damaged packaging"])
        self.assertEqual([problem.evidence for problem in result.problems], [
            "The food arrived late", "the packaging was damaged",
        ])

    def test_unsupported_review_quote_is_rejected_without_discarding_other_valid_problem(self):
        text = "The food arrived late and the packaging was damaged."
        problems = [
            Problem("Food delivery delay", "Food arrived late", "The food arrived late"),
            Problem("Damaged packaging", "Packaging was damaged", "the packaging was damaged"),
        ]
        result = _apply_review(text, problems, {
            "feedback_specificity": "specific",
            "decision": "supported",
            "supported_problem_indexes": [1, 2],
            "specificity_evidence": [
                {"index": 1, "quote": "The food arrived late."},
                {"index": 2, "quote": "The food was extremely expensive."},
            ],
        }, "identified")
        self.assertEqual(result.status, "partial")
        self.assertEqual([problem.name for problem in result.problems], ["Food delivery delay"])
        self.assertEqual(result.problems[0].evidence, "The food arrived late")

    def test_grounded_quote_from_another_problem_does_not_validate_this_problem(self):
        text = "The food arrived late and the packaging was damaged."
        problems = [
            Problem("Food delivery delay", "Food arrived late", "The food arrived late"),
            Problem("Damaged packaging", "Packaging was damaged", "the packaging was damaged"),
        ]
        result = _apply_review(text, problems, {
            "feedback_specificity": "specific",
            "decision": "supported",
            "supported_problem_indexes": [1, 2],
            "specificity_evidence": [
                {"index": 1, "quote": "The food arrived late"},
                {"index": 2, "quote": "arrived late"},
            ],
        }, "identified")
        self.assertEqual(result.status, "partial")
        self.assertEqual([problem.name for problem in result.problems], ["Food delivery delay"])

    def test_reviewer_rejection_of_one_problem_preserves_another(self):
        text = "The food arrived late and the packaging was damaged."
        problems = [
            Problem("Food delivery delay", "Food arrived late", "The food arrived late"),
            Problem("Damaged packaging", "Packaging was damaged", "the packaging was damaged"),
        ]
        result = _apply_review(text, problems, {
            "feedback_specificity": "specific",
            "decision": "partial",
            "supported_problem_indexes": [1],
            "specificity_evidence": [{"index": 1, "quote": "The food arrived late."}],
        }, "identified")
        self.assertEqual(result.status, "partial")
        self.assertEqual([problem.name for problem in result.problems], ["Food delivery delay"])

    def test_partial_review_keeps_clear_problem_and_drops_vague_candidate(self):
        text = "My food arrived late, and there was also an issue with the packaging."
        rows = [
            {"name": "Late Delivery", "description": "Food arrived late", "evidence": "My food arrived late"},
            {"name": "Packaging Issue", "description": "Something is wrong with packaging", "evidence": "issue with the packaging"},
        ]

        def extraction_and_review(prompt):
            if prompt.startswith("You are a strict completeness and specificity auditor"):
                return {"status": "partial", "problems": [rows[0]]}
            if prompt.startswith("You are an independent reviewer"):
                return {"feedback_specificity": "specific", "decision": "partial", "supported_problem_indexes": [1],
                        "specificity_evidence": [{"index": 1, "quote": "My food arrived late"}]}
            return {"status": "partial", "problems": rows}

        result = extract_problems(text, model_call=extraction_and_review)
        self.assertEqual(result.status, "partial")
        self.assertEqual([problem.name for problem in result.problems], ["Late Delivery"])

    def test_identification_and_matching_prompts_prioritize_issue_meaning_over_shared_context(self):
        from ai.problem_understanding import _judgment_prompt, _problem_prompt

        vague_prompt = _problem_prompt("Something was wrong with my order.").lower()
        self.assertIn("does not identify the actual problem", vague_prompt)
        self.assertIn("broad judgment about overall quality", vague_prompt)
        self.assertIn("observable event, failure, or condition beyond the general fact", vague_prompt)
        self.assertIn("partial", vague_prompt)
        pair_prompt = _judgment_prompt(
            Problem("Late Delivery", "Food arrived after expected time", "arrived late"),
            Problem("Damaged Packaging", "Packaging arrived broken", "packaging damaged"),
        ).lower()
        self.assertIn("shared product or event words are not enough", pair_prompt)
        self.assertIn("different product/order wording alone does not make the underlying issue different", pair_prompt)

    def test_batched_historical_extraction_reviews_each_record_independently(self):
        feedbacks = {11: "My order arrived late.", 12: "Something is wrong with the application."}

        def fake_model(prompt):
            if prompt.startswith("Independently review each feedback record"):
                return {"reviews": [
                    {"feedback_id": 11, "feedback_specificity": "specific", "decision": "supported", "supported_problem_indexes": [1],
                     "specificity_evidence": [{"index": 1, "quote": "arrived late"}]},
                    {"feedback_id": 12, "feedback_specificity": "vague", "decision": "insufficient", "supported_problem_indexes": [],
                     "specificity_evidence": []},
                ]}
            return {"analyses": [
                {"feedback_id": 11, "status": "identified", "problems": [
                    {"name": "Late Delivery", "description": "Order arrived late", "evidence": "arrived late"},
                ]},
                {"feedback_id": 12, "status": "partial", "problems": [
                    {"name": "Application malfunction", "description": "The app has a malfunction", "evidence": "Something is wrong with the application"},
                ]},
            ]}

        result = extract_problems_batch(feedbacks, model_call=fake_model)
        self.assertEqual(result[11].status, "identified")
        self.assertEqual(result[11].problems[0].name, "Late Delivery")
        self.assertEqual(result[12], Extraction("insufficient", ()))

    def test_batched_pair_judgment_fails_missing_rows_to_uncertain(self):
        pairs = [
            (Problem("Late delivery", "Order arrived late", "arrived late"),
             Problem("Delayed order", "Order arrived after promised time", "after promised time")),
            (Problem("Late delivery", "Order arrived late", "arrived late"),
             Problem("Cold food", "Meal was cold", "meal was cold")),
        ]
        result = judge_problems_batch(pairs, model_call=lambda _prompt: {"judgments": [
            {"pair_id": 0, "relation": "SAME", "confidence": "HIGH", "rationale": "Same timing issue"},
        ]})
        self.assertEqual(result[0], PairJudgment("SAME", "HIGH", "Same timing issue"))
        self.assertEqual(result[1].relation, "UNCERTAIN")

    def test_pair_judgment_distinguishes_paraphrase_from_shared_words(self):
        from ai.problem_understanding import judge_problems_batch

        pairs = [
            (Problem("Late Delivery", "The food arrived late", "arrived late"),
             Problem("Late Delivery", "The food arrived late", "food arrived late")),
            (Problem("Delayed order", "The order arrived after the promised date", "arrived after the promised date"),
             Problem("Late Delivery", "The food delivery was not on time", "delivery was not on time")),
            (Problem("Slow application loading", "The delivery app takes too long to load", "app takes too long to load"),
             Problem("Late Delivery", "The order arrived late", "order arrived late")),
        ]
        result = judge_problems_batch(pairs, model_call=lambda _prompt: {"judgments": [
            {"pair_id": 0, "relation": "SAME", "confidence": "HIGH", "rationale": "Identical reported issue"},
            {"pair_id": 1, "relation": "SAME", "confidence": "HIGH", "rationale": "Same arrival-time failure"},
            {"pair_id": 2, "relation": "RELATED_DIFFERENT", "confidence": "HIGH", "rationale": "Shared delivery context, different failure"},
        ]})
        self.assertEqual([item.relation for item in result], ["SAME", "SAME", "RELATED_DIFFERENT"])

    def test_multiple_problems_match_and_create_distinct_groups(self):
        extraction = Extraction("identified", (
            Problem("Late Delivery", "Food delivery arrived late", "arrived late"),
            Problem("Package Damage", "Packaging arrived damaged", "packaging was damaged"),
        ))

        def judge_batch(pairs):
            return [
                PairJudgment("SAME", "HIGH", "Both describe late arrival")
                if problem.name == "Late Delivery"
                else PairJudgment("RELATED_DIFFERENT", "HIGH", "Different reported issue")
                for problem, _candidate in pairs
            ]

        with (
            patch("app.services.problem_grouping_service.extract_problems", return_value=extraction),
            patch("app.services.problem_grouping_service.rank_candidates", return_value=[(0, 0.8)]),
            patch("app.services.problem_grouping_service.judge_problems_batch", side_effect=judge_batch),
        ):
            status, primary = assign_ai_problem_memberships(self.db, self.incoming)

        memberships = self.db.query(FeedbackGroupMembership).filter_by(feedback_id=self.incoming.id).order_by(
            FeedbackGroupMembership.similar_group_id,
        ).all()
        self.assertEqual(status, "MATCH")
        self.assertEqual(primary, self.group.id)
        self.assertEqual(len(memberships), 2)
        self.assertEqual(memberships[0].problem_indexes_json, [1])
        self.assertEqual(memberships[1].problem_indexes_json, [2])
        self.assertEqual(self.historical.similar_group_id, self.group.id)
        self.assertEqual(self.db.query(Feedback).count(), 2)

    def test_new_problem_group_count_includes_first_membership(self):
        extraction = Extraction("identified", (
            Problem("Account Access Failure", "The customer cannot access their account", "cannot access my account"),
        ))
        with (
            patch("app.services.problem_grouping_service.extract_problems", return_value=extraction),
            patch("app.services.problem_grouping_service.rank_candidates", return_value=[(0, 0.8)]),
            patch(
                "app.services.problem_grouping_service.judge_problems_batch",
                return_value=[PairJudgment("UNRELATED", "HIGH", "A different reported problem")],
            ),
        ):
            status, group_id = assign_ai_problem_memberships(self.db, self.incoming)

        self.assertEqual(status, "NEW_GROUP")
        group = self.db.query(SimilarGroup).filter_by(id=group_id).one()
        membership = self.db.query(FeedbackGroupMembership).filter_by(
            feedback_id=self.incoming.id,
            similar_group_id=group_id,
        ).one()
        self.assertEqual(group.occurrence_count, 1)
        self.assertEqual(membership.feedback_id, self.incoming.id)

    def test_non_high_or_uncertain_judgment_never_auto_groups(self):
        extraction = Extraction("identified", (Problem("Late Delivery", "Late arrival", "arrived late"),))
        with (
            patch("app.services.problem_grouping_service.extract_problems", return_value=extraction),
            patch("app.services.problem_grouping_service.rank_candidates", return_value=[(0, 0.8)]),
            patch("app.services.problem_grouping_service.judge_problems_batch", return_value=[PairJudgment("SAME", "MEDIUM", "Uncertain")]),
        ):
            status, primary = assign_ai_problem_memberships(self.db, self.incoming)
        self.assertEqual(status, "UNCERTAIN")
        self.assertIsNone(primary)
        self.assertEqual(self.db.query(FeedbackGroupMembership).filter_by(feedback_id=self.incoming.id).count(), 0)
        self.assertEqual(self.db.query(SimilarGroup).count(), 1)

    def test_historical_null_problem_is_not_a_candidate_and_does_not_block_new_group(self):
        analysis = self.db.query(FeedbackProblemAnalysis).filter_by(feedback_id=self.historical.id).one()
        analysis.analysis_status = "insufficient"
        analysis.problems_json = []
        extraction = Extraction("identified", (Problem("Late Delivery", "Order arrived late", "arrived late"),))
        with (
            patch("app.services.problem_grouping_service.extract_problems", return_value=extraction),
            patch("app.services.problem_grouping_service.rank_candidates") as rank,
        ):
            status, primary = assign_ai_problem_memberships(self.db, self.incoming)
        self.assertEqual(status, "NEW_GROUP")
        self.assertNotEqual(primary, self.group.id)
        self.assertEqual(rank.call_count, 0)
        self.assertEqual(self.db.query(FeedbackGroupMembership).filter_by(feedback_id=self.incoming.id).count(), 1)
        self.assertEqual(self.db.query(SimilarGroup).count(), 2)
        self.assertEqual(self.historical.similar_group_id, self.group.id)

    def test_missing_historical_analysis_is_not_reprocessed_and_fails_closed(self):
        analysis = self.db.query(FeedbackProblemAnalysis).filter_by(feedback_id=self.historical.id).one()
        self.db.delete(analysis)
        self.db.flush()
        extraction = Extraction("identified", (Problem("Late Delivery", "Order arrived late", "arrived late"),))
        with (
            patch("app.services.problem_grouping_service.extract_problems", return_value=extraction),
        ):
            status, primary = assign_ai_problem_memberships(self.db, self.incoming)
        self.assertEqual(status, "UNCERTAIN")
        self.assertIsNone(primary)
        self.assertEqual(self.db.query(FeedbackGroupMembership).filter_by(feedback_id=self.incoming.id).count(), 0)
        self.assertEqual(self.db.query(SimilarGroup).count(), 1)
        self.assertIsNone(self.db.query(FeedbackProblemAnalysis).filter_by(feedback_id=self.historical.id).first())

    def test_incoming_null_never_matches_null_or_named_group_or_creates_group(self):
        analysis = self.db.query(FeedbackProblemAnalysis).filter_by(feedback_id=self.historical.id).one()
        analysis.analysis_status = "insufficient"
        analysis.problems_json = []
        with (
            patch("app.services.problem_grouping_service.extract_problems", return_value=Extraction("insufficient", ())),
            patch("app.services.problem_grouping_service.rank_candidates") as rank,
            patch("app.services.problem_grouping_service.judge_problems_batch") as judge,
        ):
            status, primary = assign_ai_problem_memberships(self.db, self.incoming)
        self.assertEqual(status, "UNCERTAIN")
        self.assertIsNone(primary)
        self.assertEqual(rank.call_count, 0)
        self.assertEqual(judge.call_count, 0)
        self.assertEqual(self.db.query(FeedbackGroupMembership).filter_by(feedback_id=self.incoming.id).count(), 0)
        self.assertEqual(self.db.query(SimilarGroup).count(), 1)
        cached = self.db.query(FeedbackProblemAnalysis).filter_by(feedback_id=self.incoming.id).one()
        self.assertEqual(cached.analysis_status, "insufficient")
        self.assertEqual(cached.problems_json, [])

    def test_incoming_null_never_matches_a_named_historical_problem(self):
        with (
            patch("app.services.problem_grouping_service.extract_problems", return_value=Extraction("insufficient", ())),
            patch("app.services.problem_grouping_service.rank_candidates") as rank,
            patch("app.services.problem_grouping_service.judge_problems_batch") as judge,
        ):
            status, primary = assign_ai_problem_memberships(self.db, self.incoming)
        self.assertEqual(status, "UNCERTAIN")
        self.assertIsNone(primary)
        self.assertEqual(rank.call_count, 0)
        self.assertEqual(judge.call_count, 0)
        self.assertEqual(self.db.query(FeedbackGroupMembership).filter_by(feedback_id=self.incoming.id).count(), 0)
        self.assertEqual(self.db.query(SimilarGroup).count(), 1)

    def test_null_historical_member_is_excluded_when_another_named_problem_matches(self):
        null_analysis = self.db.query(FeedbackProblemAnalysis).filter_by(feedback_id=self.historical.id).one()
        null_analysis.analysis_status = "insufficient"
        null_analysis.problems_json = []
        known_group = SimilarGroup(id=902, business_id=901, title="Cold food", representative_text="Meal arrived cold", occurrence_count=1)
        known_feedback = Feedback(id=903, business_id=901, customer_name="historic2", message="The meal arrived cold.",
            submitted_at=datetime(2026, 1, 1), similar_group_id=known_group.id, status="new")
        self.db.add(known_group)
        self.db.flush()
        self.db.add(known_feedback)
        self.db.flush()
        self.db.add(FeedbackGroupMembership(feedback_id=known_feedback.id, similar_group_id=known_group.id, business_id=901,
            problem_index=0, problem_indexes_json=[0]))
        self.db.add(FeedbackProblemAnalysis(feedback_id=known_feedback.id, business_id=901, model_tag=MODEL_TAG,
            prompt_version=PROMPT_VERSION, analysis_status="identified",
            problems_json=[asdict(Problem("Cold Food", "Meal was cold", "meal arrived cold"))]))
        self.incoming.message = "The meal arrived cold."
        extraction = Extraction("identified", (Problem("Cold Food", "Meal was cold", "meal arrived cold"),))
        ranked_candidates = []

        def rank(_problem, candidates):
            ranked_candidates.extend(candidates)
            return [(0, 0.8)]

        with (
            patch("app.services.problem_grouping_service.extract_problems", return_value=extraction),
            patch("app.services.problem_grouping_service.rank_candidates", side_effect=rank),
            patch("app.services.problem_grouping_service.judge_problems_batch", return_value=[PairJudgment("SAME", "HIGH", "Same cold-food issue")]),
        ):
            status, primary = assign_ai_problem_memberships(self.db, self.incoming)
        self.assertEqual(status, "MATCH")
        self.assertEqual(primary, known_group.id)
        self.assertEqual(len(ranked_candidates), 1)
        self.assertEqual(ranked_candidates[0].name, "Cold Food")
        self.assertEqual(self.historical.similar_group_id, self.group.id)

    def test_partial_feedback_matches_clear_problem_without_assigning_null_part(self):
        extraction = Extraction("partial", (Problem("Late Delivery", "Food arrived late", "arrived late"),))
        with (
            patch("app.services.problem_grouping_service.extract_problems", return_value=extraction),
            patch("app.services.problem_grouping_service.rank_candidates", return_value=[(0, 0.8)]),
            patch("app.services.problem_grouping_service.judge_problems_batch", return_value=[PairJudgment("SAME", "HIGH", "Same delivery delay")]),
        ):
            status, primary = assign_ai_problem_memberships(self.db, self.incoming)
        self.assertEqual(status, "MATCH")
        self.assertEqual(primary, self.group.id)
        memberships = self.db.query(FeedbackGroupMembership).filter_by(feedback_id=self.incoming.id).all()
        self.assertEqual(len(memberships), 1)
        self.assertEqual(memberships[0].similar_group_id, self.group.id)

    def test_vague_part_does_not_select_unrelated_existing_group(self):
        self.incoming.message = "The application keeps crashing, and something is wrong with my order."
        extraction = Extraction("partial", (Problem("Application Crash", "The app crashes", "application keeps crashing"),))
        with (
            patch("app.services.problem_grouping_service.extract_problems", return_value=extraction),
            patch("app.services.problem_grouping_service.rank_candidates", return_value=[(0, 0.8)]),
            patch("app.services.problem_grouping_service.judge_problems_batch", return_value=[PairJudgment("RELATED_DIFFERENT", "HIGH", "Crash differs from delivery issue")]),
        ):
            status, primary = assign_ai_problem_memberships(self.db, self.incoming)
        self.assertEqual(status, "NEW_GROUP")
        self.assertNotEqual(primary, self.group.id)
        rows = self.db.query(FeedbackGroupMembership).filter_by(feedback_id=self.incoming.id).all()
        self.assertEqual(len(rows), 1)
        self.assertNotEqual(rows[0].similar_group_id, self.group.id)
        self.assertEqual(self.historical.similar_group_id, self.group.id)

    def test_three_and_five_clear_problems_are_independently_assigned(self):
        for count in (3, 5):
            with self.subTest(problem_count=count):
                self.db.query(FeedbackGroupMembership).filter_by(feedback_id=self.incoming.id).delete()
                self.db.query(SimilarGroup).filter(SimilarGroup.id != self.group.id).delete()
                self.incoming.message = "Several distinct reported issues."
                problems = tuple(
                    Problem(f"Issue {index}", f"Distinct issue number {index}", f"issue {index}")
                    for index in range(1, count + 1)
                )
                extraction = Extraction("identified", problems)
                with (
                    patch("app.services.problem_grouping_service.extract_problems", return_value=extraction),
                    patch("app.services.problem_grouping_service.rank_candidates", return_value=[(0, 0.8)]),
                    patch("app.services.problem_grouping_service.judge_problems_batch", side_effect=lambda pairs: [
                        PairJudgment("SAME", "HIGH", "Same issue") if problem.name == "Issue 1"
                        else PairJudgment("RELATED_DIFFERENT", "HIGH", "Distinct issue")
                        for problem, _candidate in pairs
                    ]),
                ):
                    status, primary = assign_ai_problem_memberships(self.db, self.incoming)
                rows = self.db.query(FeedbackGroupMembership).filter_by(feedback_id=self.incoming.id).all()
                self.assertEqual(status, "MATCH")
                self.assertEqual(primary, self.group.id)
                self.assertEqual(len(rows), count)
                self.assertEqual(len({row.similar_group_id for row in rows}), count)

    def test_legacy_membership_reuses_pair_and_records_all_ai_indexes(self):
        indexes = [1, 3, 5]
        _add_membership(self.db, self.historical, self.group.id, indexes)
        self.db.flush()
        rows = self.db.query(FeedbackGroupMembership).filter_by(
            feedback_id=self.historical.id, similar_group_id=self.group.id,
        ).all()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].problem_index, 0)
        self.assertEqual(rows[0].problem_indexes_json, [0, 1, 3, 5])


if __name__ == "__main__":
    unittest.main()
