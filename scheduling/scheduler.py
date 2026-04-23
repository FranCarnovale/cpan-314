from datetime import datetime

class Scheduler:
    def __init__(self, scrape_frequency: int, next_run_time: datetime, is_active: bool):
        self.scrape_frequency = scrape_frequency
        self.next_run_time = next_run_time
        self.is_active = is_active
    
    def schedule_scraping_cycle(self):
        pass

    def trigger_scraping(self):
        pass

    def trigger_analytics(self):
        pass

    def send_completion_notification(self):
        pass