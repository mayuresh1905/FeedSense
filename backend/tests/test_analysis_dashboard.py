from __future__ import annotations

import unittest
from datetime import date, datetime, time, timedelta
from unittest.mock import patch

from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import Action, Business, Feedback
from app.schemas.analysis import AnalysisDashboard
from app.services.analytics_service import (
    _cached_priority_sentiment,
    analysis_dashboard,
    priority_classification_for_feedback,
    priority_dashboard,
)
from app.services.dashboard_service import get_dashboard_summary
from app.routers.analysis import get_priority_dashboard
from types import SimpleNamespace


class AnalysisDashboardTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://")
        Base.metadata.create_all(self.engine)
        self.session = sessionmaker(bind=self.engine, autoflush=False)()
        self.session.add_all([
            Business(id=1, name="Analysis test business"),
            Business(id=2, name="Other business"),
        ])
        self.session.flush()

    def tearDown(self):
        self.session.close()
        Base.metadata.drop_all(self.engine)
        self.engine.dispose()

    def add_feedback(self, *, business_id=1, submitted_on, score, sentiment="Neutral", category="General"):
        item = Feedback(
            business_id=business_id,
            customer_name=f"Customer {business_id}",
            message=f"{sentiment} feedback at priority score {score}",
            submitted_at=datetime.combine(submitted_on, time(12)),
            priority_score=score,
            sentiment=sentiment,
            category=category,
            status="new",
        )
        self.session.add(item)
        self.session.flush()
        return item

    def test_analysis_priority_values_reuse_priority_score_page_results(self):
        today = date(2026, 11, 26)
        scores = [None, 1.0, 3.99, 4.0, 6.9, 7.0, 8.0, 9.0]
        feedback = [
            self.add_feedback(
                submitted_on=today,
                score=score,
                sentiment="Positive" if score in (7.0, 8.0, 9.0) else "Negative",
                category=f"Category {index}",
            )
            for index, score in enumerate(scores)
        ]
        self.add_feedback(business_id=2, submitted_on=today, score=1.0, sentiment="Neutral")

        def sentiment_result(message):
            return {"label": message.split()[0], "score": 0.0}

        with patch("app.services.analytics_service.analyze_sentiment", side_effect=sentiment_result):
            expected = priority_dashboard(self.session, 1, today, today, page=1, page_size=5)
            result = analysis_dashboard(self.session, 1, today, today, all_records=False)
            AnalysisDashboard(**result)

            self.assertEqual(result["low_priority_issues"], expected["low_priority_count"])
            self.assertEqual(result["negative_feedback"], expected["high_priority_count"])
            self.assertEqual(result["high_priority_issues"], expected["high_priority_count"])
            self.assertEqual(result["top_priority_issues"], expected["items"])
            self.assertEqual(len(result["top_priority_issues"]), 5)
            self.assertEqual(
                [item["id"] for item in result["top_priority_issues"]],
                [feedback[i].id for i in (7, 6, 5, 4, 3)],
            )

            # Analysis reflects the same read-time priority result after text changes.
            feedback[1].message = "Positive feedback at priority score 1.0"
            self.session.flush()
            refreshed = analysis_dashboard(self.session, 1, today, today, all_records=False)
            self.assertEqual(refreshed["low_priority_issues"], expected["low_priority_count"] + 1)

    def test_analysis_dashboard_avoids_reloading_feedback_for_priority_counts(self):
        today = date.today()
        for index, (sentiment, score) in enumerate((
            ("Negative", 8.0), ("Neutral", 5.0), ("Positive", 2.0), ("Negative", None),
        )):
            self.add_feedback(
                submitted_on=today,
                score=score,
                sentiment=sentiment,
                category=f"Category {index % 2}",
            )

        def sentiment_result(message):
            return {"label": message.split()[0], "score": 0.0}

        statements = [0]

        def count_statement(*_args):
            statements[0] += 1

        event.listen(self.engine, "before_cursor_execute", count_statement)
        try:
            with patch("app.services.analytics_service.analyze_sentiment", side_effect=sentiment_result):
                result = analysis_dashboard(self.session, 1, today, today, all_records=False)
        finally:
            event.remove(self.engine, "before_cursor_execute", count_statement)

        self.assertEqual(result["total_feedback"], 4)
        self.assertEqual(result["negative_feedback"], 1)
        self.assertEqual(result["high_priority_issues"], 1)
        self.assertEqual(result["low_priority_issues"], 1)
        self.assertLessEqual(statements[0], 6)

    def test_dashboard_summary_reads_feedback_once_and_preserves_counts(self):
        today = date.today()
        entries = (("Negative", 8.0), ("Neutral", 5.0), ("Positive", 2.0))
        for index, (sentiment, score) in enumerate(entries):
            feedback = self.add_feedback(
                submitted_on=today,
                score=score,
                sentiment=sentiment,
            )
            self.session.add(Action(
                business_id=1,
                feedback_id=feedback.id,
                title=f"Action {index}",
                status=("resolved" if index == 2 else "open"),
            ))
        self.session.commit()

        def sentiment_result(message):
            return {"label": message.split()[0], "score": 0.0}

        statements = [0]

        def count_statement(*_args):
            statements[0] += 1

        event.listen(self.engine, "before_cursor_execute", count_statement)
        try:
            with patch("app.services.analytics_service.analyze_sentiment", side_effect=sentiment_result):
                result = get_dashboard_summary(self.session, 1)
        finally:
            event.remove(self.engine, "before_cursor_execute", count_statement)

        self.assertEqual(result.new_feedback_count, 3)
        self.assertEqual(result.high_priority_issues_count, 1)
        self.assertEqual(result.resolved_issues_count, 1)
        self.assertEqual(statements[0], 3)

    def test_seven_day_trend_has_exact_dates_and_zero_filled_days(self):
        end = date(2026, 11, 26)
        start = date(2026, 11, 1)
        self.add_feedback(submitted_on=end - timedelta(days=6), score=5, sentiment="Positive")
        self.add_feedback(submitted_on=end - timedelta(days=4), score=5, sentiment="Neutral")
        self.add_feedback(submitted_on=end - timedelta(days=1), score=5, sentiment="Negative")
        self.add_feedback(submitted_on=end - timedelta(days=7), score=5, sentiment="Negative")

        result = analysis_dashboard(self.session, 1, start, end, all_records=False)
        trend = result["sentiment_trend"]

        self.assertEqual(len(trend), 7)
        self.assertEqual([point["date"] for point in trend], [end - timedelta(days=i) for i in range(6, -1, -1)])
        self.assertEqual(trend[0], {"date": end - timedelta(days=6), "positive": 1, "neutral": 0, "negative": 0})
        self.assertEqual(trend[1], {"date": end - timedelta(days=5), "positive": 0, "neutral": 0, "negative": 0})
        self.assertEqual(trend[2], {"date": end - timedelta(days=4), "positive": 0, "neutral": 1, "negative": 0})
        self.assertEqual(trend[5], {"date": end - timedelta(days=1), "positive": 0, "neutral": 0, "negative": 1})
        self.assertEqual(trend[6], {"date": end, "positive": 0, "neutral": 0, "negative": 0})

        self.add_feedback(submitted_on=end, score=5, sentiment="Positive")
        refreshed = analysis_dashboard(self.session, 1, start, end, all_records=False)
        self.assertEqual(refreshed["sentiment_trend"][-1]["positive"], 1)

    def test_all_records_trend_uses_current_seven_calendar_days(self):
        today = date.today()
        self.add_feedback(submitted_on=today - timedelta(days=8), score=5, sentiment="Negative")

        result = analysis_dashboard(self.session, 1, None, None, all_records=True)

        self.assertEqual(
            [point["date"] for point in result["sentiment_trend"]],
            [today - timedelta(days=i) for i in range(6, -1, -1)],
        )
        self.assertEqual(result["sentiment_trend"][-1]["negative"], 0)

    def test_priority_classification_reuses_cached_result_for_unchanged_text(self):
        message = "A repeated classification cache test text."
        _cached_priority_sentiment.cache_clear()

        first = priority_classification_for_feedback(message)
        first_cache = _cached_priority_sentiment.cache_info()
        second = priority_classification_for_feedback(message)
        second_cache = _cached_priority_sentiment.cache_info()

        self.assertEqual(first, second)
        self.assertEqual(first_cache.misses, 1)
        self.assertEqual(second_cache.hits, first_cache.hits + 1)
        self.assertEqual(second_cache.misses, first_cache.misses)

    def test_priority_page_groups_by_current_sentiment_and_preserves_insertion_order(self):
        today = date(2026, 11, 26)
        inserted = []
        entries = (
            ("Negative", 3.0),
            ("Positive", 9.0),
            ("Negative", 8.0),
            ("Neutral", 7.0),
            ("Positive", 2.0),
            ("Negative", 10.0),
        )
        for index, (sentiment, score) in enumerate(entries):
            item = Feedback(
                business_id=1,
                customer_name=f"Customer {index}",
                message=f"{'Positive' if index == 0 else sentiment} item {index}",
                submitted_at=datetime.combine(today, time(12)),
                created_at=datetime.combine(today, time(12, index)),
                priority_score=score,
                sentiment=sentiment,
                category="General",
                status="new",
            )
            self.session.add(item)
            self.session.flush()
            inserted.append(item)

        def sentiment_result(message):
            return {"label": message.split()[0], "score": 0.0}

        with patch("app.services.analytics_service.analyze_sentiment", side_effect=sentiment_result):
            first_page = get_priority_dashboard(
                start_date=today,
                end_date=today,
                all_records=True,
                page=1,
                page_size=5,
                db=self.session,
                current_user=SimpleNamespace(business_id=1),
            )
            second_page = get_priority_dashboard(
                start_date=today,
                end_date=today,
                all_records=True,
                page=2,
                page_size=5,
                db=self.session,
                current_user=SimpleNamespace(business_id=1),
            )

        results = first_page["items"] + second_page["items"]
        expected_ids = [inserted[index].id for index in (2, 5, 3, 0, 1, 4)]
        self.assertEqual([item["id"] for item in results], expected_ids)
        self.assertEqual(
            [item["sentiment"] for item in results],
            ["Negative", "Negative", "Neutral", "Positive", "Positive", "Positive"],
        )
        self.assertEqual([item["score"] for item in results], [8.0, 10.0, 7.0, 3.0, 9.0, 2.0])
        self.assertEqual(len({item["id"] for item in results}), len(inserted))

    def test_priority_page_uses_one_feedback_query_for_grouped_results(self):
        today = date(2026, 11, 26)
        for index, sentiment in enumerate(("Negative", "Neutral", "Positive")):
            self.add_feedback(
                submitted_on=today,
                score=8.0 - index,
                sentiment=sentiment,
            )
        statement_count = [0]

        def count_statement(*_args):
            statement_count[0] += 1

        event.listen(self.engine, "before_cursor_execute", count_statement)
        try:
            result = priority_dashboard(
                self.session,
                1,
                today,
                today,
                page=1,
                page_size=5,
                all_records=False,
                group_by_sentiment=True,
            )
        finally:
            event.remove(self.engine, "before_cursor_execute", count_statement)

        self.assertEqual(statement_count[0], 1)
        self.assertEqual([item["sentiment"] for item in result["items"]], ["Negative", "Neutral", "Positive"])
        self.assertEqual(result["total_feedback_analyzed"], 3)

    def test_priority_classification_maps_sentiment_consistently(self):
        cases = (
            ("The delivery was very late.", "Negative", "High"),
            ("The application keeps crashing.", "Negative", "High"),
            ("The payment failed.", "Negative", "High"),
            ("The staff were rude.", "Negative", "High"),
            ("The product arrived damaged.", "Negative", "High"),
            ("The service was disappointing.", "Negative", "High"),
            ("Please add a dark mode option.", "Neutral", "Medium"),
            ("The application works fine, but please add a dark mode option.", "Neutral", "Medium"),
            ("Wonderful experience!", "Positive", "Low"),
        )
        for text, expected_sentiment, expected_priority in cases:
            with self.subTest(text=text):
                result = priority_classification_for_feedback(text)
                self.assertEqual(result, {"sentiment": expected_sentiment, "priority": expected_priority})


if __name__ == "__main__":
    unittest.main()
