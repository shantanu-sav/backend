# import logging
# import os

# LOG_DIR = "logsc"
# LOG_FILE = "context.log"
# os.makedirs(LOG_DIR, exist_ok=True)

# logging.basicConfig(
#     level=logging.INFO,
#     filename=os.path.join(LOG_DIR, LOG_FILE),
#     filemode='a',
#     format='%(asctime)s - %(levelname)s - %(message)s'
# )

import logging
import sys

def get_logger(name: str, log_file: str = "context.log") -> logging.Logger:
    """
    Create a logger with both console (stdout) and file handlers.
    """
    logger = logging.getLogger(name)
    logger.setLevel(logging.DEBUG)  # Capture everything, filter per-handler

    # Prevent duplicate handlers if logger already exists
    if logger.handlers:
        return logger

    # --- File handler ---
    file_handler = logging.FileHandler(log_file)
    file_handler.setLevel(logging.INFO)  # Only INFO+ goes to file

    # --- Console handler (stdout) ---
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.DEBUG)  # Debug+ goes to console

    # --- Formatter ---
    formatter = logging.Formatter(
        "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
    )
    file_handler.setFormatter(formatter)
    console_handler.setFormatter(formatter)

    # --- Add handlers ---
    logger.addHandler(file_handler)
    logger.addHandler(console_handler)

    return logger