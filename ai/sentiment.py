"""Sentiment analysis using VADER. Not a separate server."""

import re

from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

_analyzer = SentimentIntensityAnalyzer()

_CURRENT_PROBLEM_PATTERN = re.compile(
    r"\b(?:crash(?:es|ed|ing)?|fail(?:s|ed|ing|ure|ures)?|broken|unusable|"
    r"error|complaint|frustrat\w*|disappoint\w*|terrible|awful|horrible|"
    r"unreliable|confusing|too\s+expensive|difficult\s+to\s+use|"
    r"does\s+not\s+work|doesn't\s+work|is\s+not\s+working|isn't\s+working|"
    r"not\s+working|keeps?\s+(?:turning\s+off|disconnecting|freezing|stopping)|"
    r"(?:cannot|can't|unable\s+to|not\s+able\s+to)\s+(?:log\s*in|sign\s*in|access|"
    r"complete|finish|place\s+(?:an?\s+)?order|make\s+(?:a\s+)?payment)|"
    r"(?:sign(?:s|ed|ing)?|log(?:s|ged|ging)?)\s+(?:me\s+)?out|"
    r"won't\s+work|cannot\s+(?:complete|finish|use)|can't\s+(?:complete|finish|use)|"
    r"not\s+exactly\s+reliable|isn't\s+exactly\s+reliable|not\s+(?:really\s+)?reliable|"
    r"cold|late|delayed|"
    r"not\s+a\s+(?:great|good|nice|pleasant)\s+experience)\b",
    re.IGNORECASE,
)
_FIX_REQUEST_PATTERN = re.compile(r"\b(?:fix(?:ing)?|repair(?:ing)?|resolve|resolving)\b", re.IGNORECASE)
_REPORTED_PROBLEM_PATTERN = re.compile(
    r"\b(?:serious|major|current|ongoing|persistent)\s+(?:problem|issue)\b|"
    r"\b(?:there\s+(?:is|was)|(?:i|we)\s+(?:have|had|found|am\s+having|are\s+having))\s+"
    r"(?:a|an|the|this|that)?\s*(?:serious|major|current|ongoing)?\s*(?:problem|issue)\b|"
    r"\b(?:problem|issue)\s+(?:with|in)\s+(?:the\s+)?(?:app|checkout|payment|dashboard|system|order|delivery)\b",
    re.IGNORECASE,
)
_SLOW_PROBLEM_PATTERN = re.compile(
    r"\b(?:too|very|extremely|unacceptably)\s+slow(?:ly)?\b|"
    r"\b(?:loads?|opens?|responds?|runs?|works?|processes?|takes?)\s+(?:(?:very|extremely|too|unacceptably)\s+)?slowly\b|"
    r"\bslow\s+(?:to\s+load|dashboard|checkout|app|site|website|system|page)\b|"
    r"\b(?:takes?|taking)\s+too\s+long\s+(?:to\s+)?(?:load|open|complete|finish|respond)\b|"
    r"\b(?:could|should|would)\s+be\s+(?:much\s+|a\s+lot\s+)?faster\b|"
    r"\b(?:waiting|wait)\s+\w+\s+(?:minutes?|seconds?).{0,55}\b(?:difficult|frustrating|unacceptable)\b",
    re.IGNORECASE,
)
_LATE_DELIVERY_PATTERN = re.compile(
    r"\b(?:not|never)\s+(?:done|delivered|arrive|arriving|received|completed)?\s*(?:in|on)\s+time\b",
    re.IGNORECASE,
)
_IMPACT_OR_ESCALATION_PATTERN = re.compile(
    r"\b(?:nobody|no one)\s+(?:helped|responded)|\b(?:reported|contacted|tried)\b.{0,70}\b(?:still|again|times?)\b|"
    r"\b(?:prevent(?:ing|s)?|unable)\b.{0,70}\b(?:complete|finish|place|submit|order)|"
    r"\b(?:lost|losing)\b.{0,60}\b(?:customers?|orders?|sales|business)|"
    r"\bstop\s+using\b|\bleave\s+(?:this\s+)?(?:app|service|platform)\b|"
    r"\b(?:how\s+am\s+i\s+supposed\s+to|isn't\s+exactly\s+reliable)\b|"
    r"\b(?:old|previous|former)\b.{0,40}\b(?:was|used\s+to\s+be)\b.{0,25}\bmuch\s+faster\b",
    re.IGNORECASE,
)
_PAID_TRANSACTION_UNFULFILLED_PATTERN = re.compile(
    r"(?=(?:\b(?:payment|amount|money|funds|fee|charge|bill|account|card)\b"
    r".{0,100}\b(?:deduct\w*|charg\w*|debit\w*|withdraw\w*|paid|pay(?:ment)?\s+went\s+through|"
    r"process\w*|tak\w*)\b|"
    r"\bpaid\b.{0,100}\b(?:booking|reservation|order|purchase|ticket|subscription|service|transfer)\b))"
    r"(?=.*\b(?:booking|reservation|order|purchase|ticket|subscription|service|transfer)\b"
    r".{0,100}\b(?:not|never|failed\s+to|wasn't|was\s+not|hasn't|has\s+not|didn't|did\s+not|without)\b"
    r".{0,40}\b(?:confirm\w*|complet\w*|plac\w*|book\w*|receiv\w*|provid\w*|deliver\w*|issu\w*)\b)",
    re.IGNORECASE | re.DOTALL,
)
_DELIVERY_PROMISE_FAILURE_PATTERN = re.compile(
    r"\b(?:order|delivery|shipment)\b.{0,90}\b(?:arriv\w*|deliver\w*|receiv\w*)\b"
    r".{0,60}\b(?:later|late|delayed)\b.{0,60}\b(?:promised|expected|estimated|scheduled)\b|"
    r"\b(?:promised|expected|estimated|scheduled)\b.{0,60}\b(?:date|time|delivery)\b"
    r".{0,90}\b(?:arriv\w*|deliver\w*|receiv\w*)\b.{0,50}\b(?:later|late|delayed)\b",
    re.IGNORECASE,
)
_SESSION_LOSS_PATTERN = re.compile(
    r"(?=.*\b(?:app|application)\b)"
    r"(?=.*\b(?:reopen|return|come\s+back|open)\w*\b)"
    r"(?=.*\b(?:sign(?:s|ed|ing)?\s+(?:me\s+)?out|log(?:s|ged|ging)?\s+(?:me\s+)?out|"
    r"sign\s*in\s*again|log\s*in\s*again|"
    r"enter\s+(?:my\s+)?login\s+details)\b)",
    re.IGNORECASE,
)
_RESOLVED_PATTERN = re.compile(
    r"\b(?:no\s+longer\s+(?:fail\w*|broken|crash\w*|work\w*)|"
    r"(?:is|was|has\s+been|have\s+been)\s+(?:fixed|resolved|working\s+again)|"
    r"(?:issue|problem|error)\s+(?:is\s+|was\s+|has\s+been\s+)?resolved|"
    r"(?:everything|all|it)\s+(?:is\s+|was\s+|now\s+)?working\s+(?:perfectly|properly|again|now)|"
    r"works?\s+(?:perfectly|properly|again|now)|(?:issue|problem)\s+(?:is\s+|was\s+)?fixed)\b",
    re.IGNORECASE,
)
_CLEAR_POSITIVE_PATTERN = re.compile(
    r"\b(?:is|are|was|were)\s+(?:very\s+)?fast\b|"
    r"\bworks?\s+correctly\b",
    re.IGNORECASE,
)
_AMBIGUOUS_NEUTRAL_PATTERN = re.compile(r"\binteresting\s+experience\b", re.IGNORECASE)
_BALANCED_NEUTRAL_PATTERN = re.compile(
    r"\bneither(?:\s+\w+){0,2}\s+good\s+nor(?:\s+\w+){0,2}\s+bad\b|"
    r"\b(?:the\s+)?(?:overall\s+)?(?:service|experience)\s+was\s+average\b|"
    r"\b(?:the\s+)?(?:service|experience)\s+was\s+acceptable\s+but\s+not\s+"
    r"(?:particularly\s+)?good\s+or\s+bad\b|"
    r"\beverything\s+was\s+acceptable\b|"
    r"\bnothing\s+(?:was\s+)?(?:particularly\s+)?impressive\s+or\s+disappointing\b",
    re.IGNORECASE,
)
_REQUEST_PATTERN = re.compile(
    r"(?:^\s*(?:please\s+)?(?:add|include|provide|introduce|support|offer|create|enable|allow|"
    r"improve|change|make)\b"
    r"|\b(?:i would like|i'd like|i want|i wish|could you|can you|would you|could we|can we|"
    r"would it be possible to|it would be (?:useful|helpful|nice|great|good)|"
    r"would be (?:useful|helpful|nice|great|good)|i suggest)\b"
    r"|\b(?:suggestion|recommendation|feature request|improvement request)\b"
    r"|^\s*(?:adding|including|providing|introducing|offering|creating|enabling|allowing)\b"
    r".{0,180}\b(?:improvement|feature|option|addition|would be (?:useful|helpful|nice|great|good)|"
    r"would help)\b"
    r"|\b(?:useful|helpful|nice|great|good|better)\s+(?:feature|option|addition|improvement)\b"
    r".{0,60}\b(?:would|could|should|to add|to have)\b"
    r"|\b(?:useful|helpful|nice|great|good|better)\s+to\s+(?:add|include|have|provide|offer|introduce)\b)",
    re.IGNORECASE,
)
_QUESTION_PATTERN = re.compile(r"\?\s*$")
_CLAUSE_BOUNDARY_PATTERN = re.compile(r"[.!?;,]+|\b(?:and|but|although|though|however|yet)\b", re.IGNORECASE)
_NEGATION_PREFIX_PATTERN = re.compile(
    r"\b(?:not|never|no\s+longer|doesn't|does\s+not|isn't|is\s+not|"
    r"wasn't|was\s+not|without)\b(?:\W+\w+){0,5}\W*$",
    re.IGNORECASE,
)


def _negative_problem_adjustment(text: str) -> float | None:
    """Detect an active complaint across clauses, including polite/mixed feedback."""
    normalized = text.replace("’", "'").replace("can't", "cannot")
    if _RESOLVED_PATTERN.search(normalized):
        return None
    if has_unfulfilled_paid_transaction(normalized):
        return -0.65
    if _DELIVERY_PROMISE_FAILURE_PATTERN.search(normalized) or _SESSION_LOSS_PATTERN.search(normalized):
        return -0.65
    clauses = re.split(r"[.!?;,]+|\b(?:but|although|though|however|yet)\b", normalized, flags=re.IGNORECASE)
    for clause in clauses:
        if _RESOLVED_PATTERN.search(clause):
            continue
        patterns = (
            _CURRENT_PROBLEM_PATTERN,
            _REPORTED_PROBLEM_PATTERN,
            _FIX_REQUEST_PATTERN,
            _SLOW_PROBLEM_PATTERN,
            _LATE_DELIVERY_PATTERN,
            _IMPACT_OR_ESCALATION_PATTERN,
        )
        for pattern in patterns:
            for match in pattern.finditer(clause):
                prefix = clause[max(0, match.start() - 45):match.start()]
                if _NEGATION_PREFIX_PATTERN.search(prefix):
                    continue
                signal = match.group(0).lower()
                if pattern is _LATE_DELIVERY_PATTERN:
                    context = clause[max(0, match.start() - 75):match.end() + 75]
                    if not re.search(r"\b(?:order|delivery|deliver\w*|food|meal|shipment|arriv\w*)\b", context, re.IGNORECASE):
                        continue
                if signal in {"cold", "late", "delayed"}:
                    context = clause[max(0, match.start() - 60):match.end() + 60]
                    if not re.search(r"\b(?:order|delivery|food|meal|shipment|arriv\w*|reply|response)\b", context, re.IGNORECASE):
                        continue
                return -0.65
    return None


def has_unfulfilled_paid_transaction(text: str | None) -> bool:
    """Identify a captured payment paired with an explicitly unfulfilled transaction."""
    return bool(_PAID_TRANSACTION_UNFULFILLED_PATTERN.search(text or ""))


def analyze_sentiment(text: str) -> dict:
    """Classify feedback as Positive, Neutral, or Negative.

    Returns label, compound score (-1 to 1), and confidence (0 to 1).
    """
    scores = _analyzer.polarity_scores(text or "")
    compound = float(scores["compound"])
    confidence = max(float(scores["pos"]), float(scores["neu"]), float(scores["neg"]))

    if compound >= 0.05:
        label = "Positive"
    elif compound <= -0.05:
        label = "Negative"
    else:
        label = "Neutral"

    normalized_text = text or ""
    balanced_neutral = _BALANCED_NEUTRAL_PATTERN.search(normalized_text)
    neutralized_text = _BALANCED_NEUTRAL_PATTERN.sub(" ", normalized_text)
    clauses = [part.strip() for part in _CLAUSE_BOUNDARY_PATTERN.split(normalized_text) if part.strip()]
    request_clauses = [part for part in clauses if _REQUEST_PATTERN.search(part)]
    request_match = bool(request_clauses)
    non_request_text = " ".join(part for part in clauses if part not in request_clauses)
    problem_text = neutralized_text if balanced_neutral else normalized_text
    problem_adjustment = _negative_problem_adjustment(problem_text)
    if problem_adjustment is not None:
        compound = problem_adjustment
        label = "Negative"
        confidence = min(confidence, 0.65)
    elif _RESOLVED_PATTERN.search(normalized_text):
        compound = max(0.35, compound)
        label = "Positive"
    elif request_match:
        remaining_compound = float(_analyzer.polarity_scores(non_request_text)["compound"])
        if non_request_text and remaining_compound <= -0.05:
            # A request must not hide a separate complaint elsewhere in the
            # feedback. Preserve VADER's negative score for that remaining text.
            compound = remaining_compound
            label = "Negative"
        else:
            compound = 0.0
            label = "Neutral"
    elif _QUESTION_PATTERN.search(normalized_text):
        # A question is a request for information, not by itself a positive or
        # negative experience.
        compound = 0.0
        label = "Neutral"
    elif balanced_neutral and abs(_analyzer.polarity_scores(neutralized_text)["compound"]) < 0.05:
        # Recognize explicit balance while preserving sentiment from any other
        # positive or negative statement in the same feedback.
        compound = 0.0
        label = "Neutral"
    elif _AMBIGUOUS_NEUTRAL_PATTERN.search(normalized_text):
        compound = 0.0
        label = "Neutral"
    elif _CLEAR_POSITIVE_PATTERN.search(normalized_text):
        compound = max(0.35, compound)
        label = "Positive"

    return {
        "label": label,
        "score": round(compound, 4),
        "confidence": round(confidence, 4),
    }


def is_feature_request(text: str | None) -> bool:
    """Return whether the existing request rules identify a suggestion/request."""
    return bool(_REQUEST_PATTERN.search(text or ""))
