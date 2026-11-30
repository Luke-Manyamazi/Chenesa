"""
Chenesa Smart Engine — local/open LLM email classifier.

Uses an OpenAI-compatible/local LLM endpoint such as Ollama.
The model is configurable so Chenesa is not tied to Gemma or Llama.
"""

import json
import logging
from typing import List

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from src.utils.models import (
    ClassificationResult,
    DELETE_CATEGORIES,
    Email,
    EmailCategory,
)
from src.classifier.prompts import CLASSIFICATION_SYSTEM_PROMPT

logger = logging.getLogger(__name__)


class LLMClassifier:
    """
    Chenesa Smart Engine.

    Sends batches of unmatched emails to a local/open LLM and converts
    the response into Chenesa ClassificationResult objects.
    """

    def __init__(
        self,
        base_url: str = "http://localhost:11434",
        model: str = "gemma3:4b",
        rate_limiter=None,
    ):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.rate_limiter = rate_limiter

    def classify_batch(
        self,
        emails: List[Email],
        old_read_threshold: int = 30,
    ) -> List[ClassificationResult]:

        if not emails:
            return []

        logger.info(
            "Chenesa Smart Engine: classifying %d emails with %s",
            len(emails),
            self.model,
        )

        try:
            response = self._call_llm(emails, old_read_threshold)
            return self._parse_response(response, emails)

        except Exception as exc:
            logger.exception("Smart Engine classification failed: %s", exc)
            return self._build_error_results(emails)

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(
            multiplier=1,
            min=1,
            max=8,
        ),
    )
    def _call_llm(
        self,
        emails: List[Email],
        old_read_threshold: int,
    ) -> str:

        if self.rate_limiter:
            self.rate_limiter.acquire("llm")

        user_prompt = self._build_user_prompt(
            emails,
            old_read_threshold,
        )

        response_schema = {
            "type": "object",
            "properties": {
                "results": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "email_num": {
                                "type": "integer"
                            },
                            "category": {
                                "type": "string",
                                "enum": [
                                    "SPAM",
                                    "MARKETING",
                                    "SOCIAL",
                                    "KEEP"
                                ]
                            },
                            "confidence": {
                                "type": "string",
                                "enum": [
                                    "high",
                                    "medium",
                                    "low"
                                ]
                            },
                            "reasoning": {
                                "type": "string"
                            }
                        },
                        "required": [
                            "email_num",
                            "category",
                            "confidence",
                            "reasoning"
                        ]
                    }
                }
            },
            "required": [
                "results"
            ]
        }

        payload = {
            "model": self.model,
            "system": CLASSIFICATION_SYSTEM_PROMPT,
            "prompt": user_prompt,
            "stream": False,
            "format": response_schema,
            "options": {
                "temperature": 0,
            },
        }

        url = f"{self.base_url}/api/generate"

        with httpx.Client(timeout=120.0) as client:
            response = client.post(url, json=payload)
            response.raise_for_status()

        data = response.json()

        return data.get("response", "")

    def _build_user_prompt(
        self,
        emails: List[Email],
        old_read_threshold: int,
    ) -> str:

        lines = [
            f"OLD_READ threshold: {old_read_threshold} days.",
            "",
            "Classify the following emails.",
            "",
        ]

        for index, email in enumerate(emails, start=1):
            lines.extend(
                [
                    f"EMAIL {index}",
                    f"ID: {email.id}",
                    f"Sender: {email.sender}",
                    f"Subject: {email.subject}",
                    f"Date: {email.date.isoformat()}",
                    f"Read: {'YES' if email.is_read else 'NO'}",
                    f"Preview: {email.snippet}",
                    "",
                ]
            )

        lines.append(
            "Return one classification for EVERY email."
        )

        lines.append(
            f"You MUST return exactly {len(emails)} classifications."
        )

        lines.append(
            "Return the JSON object with a 'results' array. "
            "Never return a single classification object."
        )

    def _parse_response(
        self,
        response_text: str,
        emails: List[Email],
    ) -> List[ClassificationResult]:

        if not response_text:
            raise ValueError("LLM returned an empty response")

        text = response_text.strip()

        # Some models occasionally return markdown despite the instruction.
        if text.startswith("```"):
            text = text.replace("```json", "", 1)
            text = text.replace("```", "")
            text = text.strip()

        parsed = json.loads(text)

        if isinstance(parsed, dict):
            # Some models wrap the array in {"results": [...]}
            parsed = parsed.get("results", [])

        if not isinstance(parsed, list):
            raise ValueError("LLM response is not a JSON array")

        if len(parsed) != len(emails):
            raise ValueError(
                f"Expected {len(emails)} classifications, " f"received {len(parsed)}"
            )

        results = []

        for email, item in zip(emails, parsed):

            category = self._normalise_category(item.get("category"))

            confidence = self._normalise_confidence(item.get("confidence"))

            reasoning = str(item.get("reasoning", "")).strip()

            action = self._determine_action(category)

            results.append(
                ClassificationResult(
                    email_id=email.id,
                    category=category,
                    confidence=confidence,
                    reasoning=reasoning or "Classified by Chenesa Smart Engine.",
                    action_taken=action,
                )
            )

        return results

    @staticmethod
    def _normalise_category(value) -> EmailCategory:

        if not value:
            return EmailCategory.UNKNOWN

        value = str(value).upper().strip()

        try:
            return EmailCategory(value)
        except ValueError:
            logger.warning(
                "Unknown LLM category received: %s",
                value,
            )
            return EmailCategory.UNKNOWN

    @staticmethod
    def _normalise_confidence(value) -> str:

        value = str(value or "low").lower().strip()

        if value not in {"high", "medium", "low"}:
            return "low"

        return value

    @staticmethod
    def _determine_action(category: EmailCategory) -> str:

        if category in DELETE_CATEGORIES:
            return "pending_delete"

        if category == EmailCategory.UNKNOWN:
            return "skipped_error"

        return "kept"

    @staticmethod
    def _build_error_results(
        emails: List[Email],
    ) -> List[ClassificationResult]:

        return [
            ClassificationResult(
                email_id=email.id,
                category=EmailCategory.UNKNOWN,
                confidence="low",
                reasoning="Chenesa Smart Engine could not classify this email.",
                action_taken="skipped_error",
            )
            for email in emails
        ]
