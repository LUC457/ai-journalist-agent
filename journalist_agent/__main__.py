"""Start the app: python -m journalist_agent"""

import argparse
import logging
import sys
import threading
import webbrowser

import uvicorn

from journalist_agent.config import get_settings
from journalist_agent.server import create_app


def main() -> None:
    parser = argparse.ArgumentParser(prog="journalist_agent", description="Start AI Journalist Agent.")
    parser.add_argument("--port", type=int, help="port to use (default 8600)")
    parser.add_argument("--no-browser", action="store_true", help="do not open a browser window")
    options = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    # These libraries log full request URLs, and SerpAPI's contain the key.
    for name in ("httpx", "httpx2", "httpcore", "google_genai"):
        logging.getLogger(name).setLevel(logging.WARNING)

    settings = get_settings()
    port = options.port or settings.port
    if not settings.is_local_only and not settings.app_password:
        sys.exit(
            f"HOST is {settings.host}, so other computers could open this app and use your API keys.\n"
            "Set APP_PASSWORD in the .env file, or remove HOST to use the app on this computer only."
        )
    address = f"http://{'localhost' if settings.is_local_only else settings.host}:{port}"
    print(f"\nAI Journalist Agent is running at {address}\nPress Ctrl+C to stop.\n")
    if settings.is_local_only and not options.no_browser:
        threading.Timer(1.0, webbrowser.open, [address]).start()
    uvicorn.run(create_app(settings), host=settings.host, port=port, log_level="warning")


if __name__ == "__main__":
    main()
