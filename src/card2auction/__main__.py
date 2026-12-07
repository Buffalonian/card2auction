from __future__ import annotations

import uvicorn

from card2auction.config import get_settings
from card2auction.web.app import create_app


def main() -> None:
    settings = get_settings()
    app = create_app(settings)
    uvicorn.run(app, host=settings.host, port=settings.port, log_level="info")


if __name__ == "__main__":
    main()
