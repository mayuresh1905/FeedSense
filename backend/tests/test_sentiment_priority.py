import unittest

from ai.categorization import categorize_feedback
from ai.priority import calculate_priority, calculate_severity_score
from ai.sentiment import analyze_sentiment


CASES = (
    (
        "My order arrived much later than the promised delivery date, and I had to wait several extra days to receive it.",
        "Negative",
        "Medium",
        "Medium",
    ),
    (
        "Whenever I reopen the mobile app, it asks me to sign in again instead of keeping me logged in.",
        "Negative",
        "Medium",
        "Medium",
    ),
    ("Please add a dark mode option to the application.", "Neutral", "Low", "Medium"),
    (
        "The application is very easy to use, and I really like its design.",
        "Positive",
        "Low",
        "Low",
    ),
    (
        "I cannot log in to my account at all, and I cannot access any of my account information.",
        "Negative",
        "High",
        "High",
    ),
    (
        "The button is slightly difficult to find, but I can still use the application.",
        "Negative",
        "Low",
        "Low",
    ),
)


def band(score: float) -> str:
    return "High" if score >= 7 else "Medium" if score >= 4 else "Low"


def analyze(text: str, recency_hours: float = 0.0):
    sentiment = analyze_sentiment(text)
    category = categorize_feedback(text)
    impact = 1.4
    severity = calculate_severity_score(
        sentiment_label=sentiment["label"],
        sentiment_score=sentiment["score"],
        issue_text=text,
        category=category,
        customer_impact=impact,
    )
    priority_score = calculate_priority(
        sentiment_score=sentiment["score"],
        sentiment_label=sentiment["label"],
        severity_score=severity,
        category=category,
        recency_hours=recency_hours,
        customer_impact=impact,
        issue_text=text,
    )
    return sentiment, severity, priority_score, band(priority_score)


class SentimentPriorityTests(unittest.TestCase):
    def test_six_required_examples(self):
        for text, expected_sentiment, expected_severity, expected_priority in CASES:
            with self.subTest(text=text):
                sentiment, severity, _, priority = analyze(text)
                self.assertEqual(sentiment["label"], expected_sentiment)
                self.assertEqual(band(severity), expected_severity)
                self.assertEqual(priority, expected_priority)

    def test_same_impact_paraphrases_are_consistent(self):
        delivery = (
            "My order was delivered several days later than promised.",
            "The delivery arrived several days late after the scheduled date.",
        )
        sessions = (
            "Whenever I reopen the mobile app, it asks me to sign in again instead of keeping me logged in.",
            "I have to sign in again every time I open the mobile app.",
            "I really like using the app, but it keeps signing me out whenever I reopen it.",
            "The mobile app logs me out every time I reopen it.",
        )
        for group in (delivery, sessions):
            results = [analyze(text) for text in group]
            self.assertTrue(all(result[0]["label"] == "Negative" for result in results))
            self.assertEqual({result[1] for result in results}, {results[0][1]})
            self.assertEqual({result[3] for result in results}, {"Medium"})

    def test_meaning_not_single_keywords_controls_sentiment(self):
        self.assertEqual(analyze_sentiment("The payment system is not working.")["label"], "Negative")
        self.assertEqual(
            analyze_sentiment("Please improve the payment system by adding more options.")["label"],
            "Neutral",
        )
        self.assertEqual(analyze_sentiment("The payment system works perfectly.")["label"], "Positive")
        self.assertEqual(
            analyze_sentiment("Thank you, but the payment system still fails sometimes.")["label"],
            "Negative",
        )

    def test_paid_transaction_without_confirmed_fulfillment_is_negative_high(self):
        for text in (
            "The payment was deducted from my bank account, but the booking was never confirmed.",
            "I paid for the reservation, but it was never confirmed.",
            "My card was charged, but the order was not placed.",
        ):
            with self.subTest(text=text):
                sentiment, severity, priority_score, priority = analyze(text)
                self.assertEqual(sentiment["label"], "Negative")
                self.assertEqual(band(severity), "High")
                self.assertEqual(band(priority_score), "High")
                self.assertEqual(priority, "High")

    def test_confirmed_paid_transactions_are_not_marked_high_by_new_rule(self):
        for text in (
            "The payment was deducted and my booking was confirmed.",
            "My card was charged and the order was placed successfully.",
        ):
            with self.subTest(text=text):
                sentiment, severity, _, priority = analyze(text)
                self.assertNotEqual(sentiment["label"], "Negative")
                self.assertLess(severity, 7.0)
                self.assertNotEqual(priority, "High")

    def test_feature_requests_low_severity_but_medium_priority(self):
        for text in (
            "Please add a dark mode option to the application.",
            "It would be helpful to have more payment options.",
        ):
            sentiment, severity, _, priority = analyze(text)
            self.assertEqual(sentiment["label"], "Neutral")
            self.assertLess(severity, 4.0)
            self.assertEqual(priority, "Medium")

    def test_general_neutral_observations_keep_low_severity_and_medium_priority(self):
        observations = (
            "The app version is 4.2 and was released on Monday.",
            "The food was served at a normal temperature and the portion size was as expected.",
            "I ordered the meal for lunch. The food arrived in the expected time and the portion was standard.",
        )
        for text in observations:
            with self.subTest(text=text):
                sentiment, severity, _, priority = analyze(text)
                self.assertEqual(sentiment["label"], "Neutral")
                self.assertLess(severity, 4.0)
                self.assertEqual(priority, "Medium")

    def test_explicitly_balanced_feedback_is_neutral_and_medium_priority(self):
        cases = (
            "The service was neither particularly good nor bad. The overall experience was average, and everything was acceptable.",
            "The service was neither good nor bad.",
            "The overall experience was average.",
            "The experience was acceptable but not particularly good or bad.",
            "Everything was acceptable, and the service was neither good nor bad.",
        )
        for text in cases:
            with self.subTest(text=text):
                sentiment, _, priority_score, priority = analyze(text)
                self.assertEqual(sentiment["label"], "Neutral")
                self.assertEqual(sentiment["score"], 0.0)
                self.assertEqual(priority_score, 5.0)
                self.assertEqual(priority, "Medium")

    def test_balanced_neutral_phrases_do_not_override_other_sentiment(self):
        self.assertEqual(analyze_sentiment("The service was excellent.")["label"], "Positive")
        self.assertEqual(analyze_sentiment("The service was terrible.")["label"], "Negative")
        self.assertEqual(
            analyze_sentiment("The service was average, but the staff were extremely rude.")["label"],
            "Negative",
        )
        self.assertEqual(
            analyze_sentiment("The service was excellent, but the staff were extremely rude.")["label"],
            "Negative",
        )

    def test_problem_request_neutral_and_compliment_examples(self):
        expected = {
            "The delivery was very late.": "Negative",
            "The application keeps crashing.": "Negative",
            "The payment failed.": "Negative",
            "The staff were rude.": "Negative",
            "The product arrived damaged.": "Negative",
            "The service was disappointing.": "Negative",
            "Please add a dark mode option.": "Neutral",
            "Please introduce more payment methods.": "Neutral",
            "It would be helpful to have an order tracking feature.": "Neutral",
            "I suggest improving the application navigation.": "Neutral",
            "Please provide more detailed notifications.": "Neutral",
            "The overall experience was average.": "Neutral",
            "The service was neither good nor bad.": "Neutral",
            "Everything was acceptable.": "Neutral",
            "The application works as expected.": "Neutral",
            "Nothing was particularly impressive or disappointing.": "Neutral",
            "The staff were very helpful.": "Positive",
            "Excellent customer service.": "Positive",
            "The delivery was fast and smooth.": "Positive",
            "I am very satisfied with the product.": "Positive",
            "Wonderful experience!": "Positive",
            "The service was neither particularly good nor bad. The overall experience was average, and everything was acceptable.": "Neutral",
            "The application works fine, but please add a dark mode option.": "Neutral",
        }
        for text, expected_label in expected.items():
            with self.subTest(text=text):
                self.assertEqual(analyze_sentiment(text)["label"], expected_label)

    def test_complaints_are_not_hidden_by_requests_or_positive_wording(self):
        for text in (
            "The application works fine, but the payment keeps failing. Please add a dark mode option.",
            "The service was excellent, but the staff were extremely rude.",
        ):
            with self.subTest(text=text):
                self.assertEqual(analyze_sentiment(text)["label"], "Negative")

    def test_positive_and_negative_priority_bands_follow_severity(self):
        for text, expected_sentiment, expected_severity, expected_priority in CASES:
            sentiment, severity, priority_score, priority = analyze(text)
            self.assertEqual(sentiment["label"], expected_sentiment)
            self.assertEqual(priority, expected_priority)
            if expected_sentiment == "Negative":
                self.assertEqual(band(severity), expected_severity)
                self.assertEqual(band(priority_score), band(severity))

    def test_customer_impact_raises_issue_severity(self):
        low_impact = calculate_severity_score(
            "Negative", -0.65, "The app is broken and frustrating.",
            customer_impact=1.0,
        )
        higher_impact = calculate_severity_score(
            "Negative", -0.65, "The app is broken and frustrating.",
            customer_impact=3.0,
        )
        self.assertGreater(higher_impact, low_impact)
        self.assertLess(higher_impact, 7.0)

    def test_categorization_respects_enabled_categories(self):
        self.assertEqual(
            categorize_feedback("Please add dark mode.", ["Feature", "Other"]),
            "Feature",
        )
        self.assertIsNone(categorize_feedback("The application keeps crashing.", ["Feature"]))
        self.assertIsNone(categorize_feedback("The application keeps crashing.", []))
        self.assertIsNone(categorize_feedback("An ordinary observation.", ["Feature"]))


if __name__ == "__main__":
    unittest.main()
