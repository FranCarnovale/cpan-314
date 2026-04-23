

class ClaudeAPIClient:
    def __init__(self, api_key: str, model: str, max_tokens: int, api_calls_count: int, api_cost_total: float):
        self.api_key = api_key
        self.model = model
        self.max_tokens = max_tokens
        self.api_calls_count = api_calls_count
        self.api_cost_total = api_cost_total
    
    def extract_job_data(self, job_text: str) -> dict:
        pass

    def validate_company(self, company_info: dict) -> dict:
        pass

    def parse_response(self, response: str) -> dict:
        pass

    def track_usage(self, tokens: int) -> None:
        pass

    def get_cost_report(self) -> dict:
        return {
            "api_calls_count": self.api_calls_count,
            "api_cost_total": self.api_cost_total,
            "model": self.model,
            "max_tokens": self.max_tokens,
        }
