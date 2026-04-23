from datetime import datetime
from pathlib import Path

class Logger:
    def __init__(self, log_file_path: str = "logs/app.log", log_level: str = "INFO"):
        self.log_file_path = Path(log_file_path)
        self.log_level = log_level.upper()
        self.log_file_path.parent.mkdir(parents=True, exist_ok=True) # creates directory if it doesn't exist
        self.logs = []

    def _write(self, level: str, message: str):
        levels = ["INFO", "WARNING", "ERROR"]
        if levels.index(level) < levels.index(self.log_level):
            return
        
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        log_entry = f"[{timestamp}] [{level}] {message}"
        print(log_entry)
        self.logs.append({
            "timestamp": timestamp,
            "level": level,
            "message": message
        })
        with self.log_file_path.open("a", encoding="utf-8") as f:
            f.write(log_entry + "\n")

    def log_info(self, message: str):
        self._write("INFO", message)
    
    def log_warning(self, message: str):
        self._write("WARNING", message)
    
    def log_error(self, message: str):
        self._write("ERROR", message)
    
    def get_error_summary(self) -> dict:
        summary = {
            "INFO": 0,
            "WARNING": 0,
            "ERROR": 0
        }    
        for log in self.logs:
            level = log["level"]
            if level in summary:
                summary[level] += 1
        return summary
    
    