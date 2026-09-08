import os
import json
import datetime

class Logger:
    def __init__(self):
        self.log_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), '../../logs'))
        os.makedirs(self.log_dir, exist_ok=True)
        self.log_file = os.path.join(self.log_dir, 'ultron_brain.log')

    def log(self, level, category, message, data=None):
        timestamp = datetime.datetime.now(datetime.timezone.utc).isoformat()
        data_str = f" | Data: {json.dumps(data)}" if data else ""
        log_line = f"[{timestamp}] [{level.upper()}] [{category}] {message}{data_str}\n"

        try:
            with open(self.log_file, 'a', encoding='utf-8') as f:
                f.write(log_line)
        except Exception as e:
            print(f"Failed to write to log file: {e}")

        print(f"[ULTRON LOG] [{category}] {message}")

    def info(self, category, message, data=None):
        self.log('info', category, message, data)

    def success(self, category, message, data=None):
        self.log('success', category, message, data)

    def warn(self, category, message, data=None):
        self.log('warn', category, message, data)

    def error(self, category, message, error_obj=None):
        err_data = None
        if error_obj:
            err_data = {
                "message": str(error_obj),
                "stack": getattr(error_obj, '__traceback__', str(error_obj))
            }
        self.log('error', category, message, err_data)

logger = Logger()
