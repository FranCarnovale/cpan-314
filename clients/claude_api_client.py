"""
Claude API client used to check and improve what the keyword parser extracts.

Rules agreed with the stakeholder:
- Job title, company, link and certifications must be right. A certification
  that is asked for but not named exactly is kept as "(unspecified)" and the
  job is flagged for a person to review, never guessed.
- Salary is only filled in when the posting states it. Claude never estimates it.
- Companies that only partly work with drones are tagged "Other" or "Dual use"
  and flagged for review instead of being decided automatically.
- Claude only checks new postings and postings already flagged for review.
- Spending stops at a monthly budget (default $50), tracked in a small JSON file.

Needs the `anthropic` package and an API key (ANTHROPIC_API_KEY, or a profile
from `ant auth login`). The key and billing belong to the organization's
Claude account, not a personal one; on the hosted weekly run the key is stored
as a secret (see README).
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

MODEL = "claude-opus-5-5"
MONTHLY_BUDGET_USD = 50.0

# Price per million tokens for the model above (input, output).
PRICE_PER_MILLION = {"claude-opus-5-5": (4.00, 20.00)}

# Job text past this length is boilerplate (benefits, legal notices) and is cut
# to keep the cost per posting predictable.
MAX_JOB_TEXT_CHARS = 20_000

# A request is not started unless at least this much budget is left, so one
# call cannot push the month over the cap.
MIN_BUDGET_PER_CALL_USD = 0.25

# Share of the monthly budget at which the weekly email warns that spending is
# getting close to the cap, so the budget can be raised before checks stop.
BUDGET_WARNING_SHARE = 0.8

SEGMENTS = ["Commercial", "Defense", "Dual use", "Other"]
EXPERIENCE_LEVELS = ["Intern", "Junior", "Mid", "Senior", "Lead", "Director", ""]

JOB_SYSTEM_PROMPT = """You extract structured data from drone industry job postings for a public job board.
Candidates rely on this data, so a wrong value is worse than an empty one.

Rules:
- certifications: only certifications the posting asks for. Use the exact name when the posting gives it
  (for example "Transport Canada Advanced RPAS", "Transport Canada Basic RPAS", "FAA Part 107", "P.Eng.", "PMP").
  When the posting asks for a certification without naming it exactly (for example "drone pilot licence" or
  "FAA certification"), write what it says followed by " (unspecified)", such as "FAA (unspecified)".
  Do not infer a certification from the type of role.
- salary_min and salary_max: yearly amounts only when the posting states a salary. Otherwise 0. Never estimate.
- experience_level: one of Intern, Junior, Mid, Senior, Lead, Director, or "" when the posting does not make it clear.
- skills: technical skills and tools the posting asks for, short names (for example "Python", "ROS", "LiDAR").
- is_drone_related: true when the role works on or with drones, RPAS, UAVs or their systems.
- uncertain: true when any field above was a judgement call a person should check; explain in uncertain_reason."""

JOB_SCHEMA = {
    "type": "object",
    "properties": {
        "certifications": {"type": "array", "items": {"type": "string"}},
        "skills": {"type": "array", "items": {"type": "string"}},
        "experience_level": {"type": "string", "enum": EXPERIENCE_LEVELS},
        "salary_min": {"type": "number"},
        "salary_max": {"type": "number"},
        "is_drone_related": {"type": "boolean"},
        "uncertain": {"type": "boolean"},
        "uncertain_reason": {"type": "string"},
    },
    "required": ["certifications", "skills", "experience_level", "salary_min", "salary_max",
                 "is_drone_related", "uncertain", "uncertain_reason"],
    "additionalProperties": False,
}

COMPANY_SYSTEM_PROMPT = """You classify companies for a drone industry job board.
Segments: Commercial (civil drone products or services), Defense (military customers), Dual use (both),
Other (drones are a small or unclear part of the business). When you are not sure, use Other and set
needs_review to true. A person makes the final decision, so explain your reasoning in one or two sentences."""

COMPANY_SCHEMA = {
    "type": "object",
    "properties": {
        "drone_segment": {"type": "string", "enum": SEGMENTS},
        "is_drone_industry": {"type": "boolean"},
        "needs_review": {"type": "boolean"},
        "reason": {"type": "string"},
    },
    "required": ["drone_segment", "is_drone_industry", "needs_review", "reason"],
    "additionalProperties": False,
}


class BudgetExceededError(RuntimeError):
    pass


class ClaudeAPIClient:
    def __init__(self, api_key: str | None = None, model: str = MODEL, max_tokens: int = 4000,
                 api_calls_count: int = 0, api_cost_total: float = 0.0,
                 monthly_budget: float = MONTHLY_BUDGET_USD, usage_file: str = "claude_usage.json",
                 client=None):
        self.api_key = api_key
        self.model = model
        self.max_tokens = max_tokens
        self.api_calls_count = api_calls_count
        self.api_cost_total = api_cost_total
        self.monthly_budget = monthly_budget
        self.usage_file = Path(usage_file)
        self._client = client  # tests pass a stand-in here; otherwise created on first use

    # Public methods

    def extract_job_data(self, job_text: str, title: str = "", company_name: str = "") -> dict:
        """
        Returns certifications, skills, experience level, stated salary, whether
        the role is drone related, and whether a person should check the result.
        """
        content = (f"Company: {company_name}\nJob title: {title}\n\n"
                   f"<job_posting>\n{(job_text or '')[:MAX_JOB_TEXT_CHARS]}\n</job_posting>")
        data = self._ask(JOB_SYSTEM_PROMPT, content, JOB_SCHEMA)

        # Salary is only kept as a plausible stated range; anything else is blank.
        low, high = float(data.get("salary_min") or 0), float(data.get("salary_max") or 0)
        if not (10_000 <= low <= high <= 1_000_000):
            low = high = 0.0
        data["salary_min"], data["salary_max"] = low, high
        return data

    def validate_company(self, company_info: dict) -> dict:
        """
        Suggests a drone segment for a company. The result is a suggestion for
        a person to confirm, so needs_review is always true when the segment is Other.
        """
        content = "\n".join(f"{key}: {value}" for key, value in company_info.items() if value)
        data = self._ask(COMPANY_SYSTEM_PROMPT, content, COMPANY_SCHEMA)
        if data.get("drone_segment") == "Other":
            data["needs_review"] = True
        return data

    def parse_response(self, response) -> dict:
        """
        Reads the JSON answer from a Messages API response. Raises ValueError
        when Claude declined or the answer was cut off.
        """
        if response.stop_reason == "refusal":
            raise ValueError("Claude declined to answer this request")
        if response.stop_reason == "max_tokens":
            raise ValueError("Claude's answer was cut off (max_tokens reached)")
        text = next((block.text for block in response.content if block.type == "text"), "")
        return json.loads(text)

    def track_usage(self, input_tokens: int, output_tokens: int = 0) -> float:
        """
        Records one call and its cost for this month. Returns the call's cost.
        """
        input_price, output_price = PRICE_PER_MILLION.get(self.model, PRICE_PER_MILLION[MODEL])
        cost = (input_tokens * input_price + output_tokens * output_price) / 1_000_000

        self.api_calls_count += 1
        self.api_cost_total += cost

        usage = self._load_usage()
        month = usage.setdefault(self._month(), {"calls": 0, "cost_usd": 0.0})
        month["calls"] += 1
        month["cost_usd"] = round(month["cost_usd"] + cost, 6)
        self.usage_file.write_text(json.dumps(usage, indent=2, sort_keys=True), encoding="utf-8")
        return cost

    def get_cost_report(self) -> dict:
        month = self._load_usage().get(self._month(), {"calls": 0, "cost_usd": 0.0})
        return {
            "api_calls_count": self.api_calls_count,
            "api_cost_total": round(self.api_cost_total, 4),
            "model": self.model,
            "max_tokens": self.max_tokens,
            "month": self._month(),
            "month_calls": month["calls"],
            "month_cost_usd": round(month["cost_usd"], 4),
            "monthly_budget_usd": self.monthly_budget,
            "budget_left_usd": round(self.budget_left(), 4),
            "budget_status": self.budget_status(),
        }

    def budget_status(self) -> str:
        """
        "ok", "near_cap" (BUDGET_WARNING_SHARE of the budget used) or "reached"
        (checks have stopped for the rest of the month).
        """
        left = self.budget_left()
        if left < MIN_BUDGET_PER_CALL_USD:
            return "reached"
        if self.monthly_budget - left >= self.monthly_budget * BUDGET_WARNING_SHARE:
            return "near_cap"
        return "ok"

    def budget_left(self) -> float:
        spent = self._load_usage().get(self._month(), {}).get("cost_usd", 0.0)
        return self.monthly_budget - spent

    # Helpers

    def _ask(self, system_prompt: str, content: str, schema: dict) -> dict:
        if self.budget_left() < MIN_BUDGET_PER_CALL_USD:
            raise BudgetExceededError(
                f"Monthly Claude budget of ${self.monthly_budget:.2f} reached; skipping Claude checks.")

        response = self._get_client().beta.messages.create(
            model=self.model,
            max_tokens=self.max_tokens,
            system=system_prompt,
            messages=[{"role": "user", "content": content}],
            output_config={"effort": "medium", "format": {"type": "json_schema", "schema": schema}},
            # If a request is declined by a safety check, retry it on a fallback model.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        self.track_usage(response.usage.input_tokens, response.usage.output_tokens)
        return self.parse_response(response)

    def _get_client(self):
        if self._client is None:
            import anthropic  # imported here so the rest of the project works without it
            self._client = anthropic.Anthropic(api_key=self.api_key) if self.api_key else anthropic.Anthropic()
        return self._client

    def _load_usage(self) -> dict:
        try:
            return json.loads(self.usage_file.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            return {}

    @staticmethod
    def _month() -> str:
        return date.today().strftime("%Y-%m")
