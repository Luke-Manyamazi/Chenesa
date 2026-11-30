"""
Test Chenesa Smart Engine with local Gemma via Ollama.

This test:
- Creates fake email data
- Sends it to the local Gemma model
- Tests JSON classification
- Does NOT connect to Gmail
- Does NOT delete anything
"""

import sys
from datetime import datetime, timedelta
from pathlib import Path

# Make backend imports work when running from the backend directory
sys.path.insert(0, str(Path(__file__).resolve().parent))

from src.classifier.llm_classifier import LLMClassifier
from src.utils.models import Email


def create_test_emails():
    """Create safe fake emails for testing."""

    now = datetime.now()

    return [
        Email(
            id="test-001",
            account_name="test",
            sender="deals@example.com",
            subject="50% OFF - Weekend Sale!",
            date=now,
            is_read=False,
            snippet="Shop our biggest weekend sale and save 50% on selected products.",
        ),

        Email(
            id="test-002",
            account_name="test",
            sender="security-alert@fakebank.example",
            subject="URGENT: Your account has been compromised",
            date=now,
            is_read=False,
            snippet="Click this link immediately to verify your bank account and prevent suspension.",
        ),

        Email(
            id="test-003",
            account_name="test",
            sender="notifications@linkedin.com",
            subject="You have 5 new LinkedIn notifications",
            date=now,
            is_read=True,
            snippet="Someone viewed your profile and you have new connection notifications.",
        ),

        Email(
            id="test-004",
            account_name="test",
            sender="john@example.com",
            subject="Meeting tomorrow",
            date=now,
            is_read=False,
            snippet="Hi Luke, just confirming that we're meeting tomorrow at 10am to discuss the project.",
        ),

        Email(
            id="test-005",
            account_name="test",
            sender="payroll@company.example",
            subject="Your payslip for August 2026",
            date=now - timedelta(days=60),
            is_read=True,
            snippet="Your August 2026 salary payslip is now available.",
        ),
    ]


def main():

    print("=" * 70)
    print("CHENESA SMART ENGINE TEST")
    print("=" * 70)
    print()

    emails = create_test_emails()

    print(f"Testing {len(emails)} emails with Gemma...")
    print()

    classifier = LLMClassifier(
        base_url="http://localhost:11434",
        model="gemma3:4b",
        rate_limiter=None,
    )

    results = classifier.classify_batch(
        emails,
        old_read_threshold=30,
    )

    print("=" * 70)
    print("RESULTS")
    print("=" * 70)

    for email, result in zip(emails, results):

        print()
        print(f"Email:      {email.id}")
        print(f"Subject:    {email.subject}")
        print(f"Category:   {result.category.value}")
        print(f"Confidence: {result.confidence}")
        print(f"Action:     {result.action_taken}")
        print(f"Reason:     {result.reasoning}")

    print()
    print("=" * 70)

    errors = [
        result
        for result in results
        if result.category.value == "UNKNOWN"
    ]

    if errors:
        print(f"❌ TEST FAILED: {len(errors)} emails returned UNKNOWN")
        return 1

    print("✅ TEST PASSED: All emails received valid classifications.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())