from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path

from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

from card2auction.db.repo import Repo
from card2auction.pairing import StreamPairer, is_image, pair_files

log = logging.getLogger(__name__)


async def wait_until_stable(path: Path, stable_seconds: float, timeout: float = 120.0) -> bool:
    """Poll file size until it stops changing (partial downloads/copies)."""
    deadline = time.monotonic() + timeout
    last = -1
    stable_since: float | None = None
    while time.monotonic() < deadline:
        try:
            size = path.stat().st_size
        except FileNotFoundError:
            return False
        now = time.monotonic()
        if size == last and size > 0:
            if stable_since is None:
                stable_since = now
            elif now - stable_since >= stable_seconds:
                return True
        else:
            last = size
            stable_since = None
        await asyncio.sleep(0.25)
    return False


class _Handler(FileSystemEventHandler):
    def __init__(self, loop: asyncio.AbstractEventLoop, queue: asyncio.Queue[Path]) -> None:
        super().__init__()
        self.loop = loop
        self.queue = queue

    def on_created(self, event):  # type: ignore[no-untyped-def]
        if event.is_directory:
            return
        path = Path(event.src_path)
        if is_image(path):
            self.loop.call_soon_threadsafe(self.queue.put_nowait, path)

    def on_modified(self, event):  # type: ignore[no-untyped-def]
        self.on_created(event)


class InboxWatcher:
    def __init__(
        self,
        inbox: Path,
        repo: Repo,
        *,
        stable_seconds: float = 1.5,
        flush_after: float = 30.0,
    ) -> None:
        self.inbox = inbox
        self.repo = repo
        self.stable_seconds = stable_seconds
        self.flush_after = flush_after
        self._pairer = StreamPairer()
        self._queue: asyncio.Queue[Path] = asyncio.Queue()
        self._observer: Observer | None = None
        self._task: asyncio.Task[None] | None = None
        self._seen: set[str] = set()

    async def start(self) -> None:
        await self.scan_existing()
        loop = asyncio.get_running_loop()
        handler = _Handler(loop, self._queue)
        observer = Observer()
        observer.schedule(handler, str(self.inbox), recursive=False)
        observer.start()
        self._observer = observer
        self._task = asyncio.create_task(self._run(), name="inbox-watcher")
        log.info("watching inbox %s", self.inbox)

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        if self._observer:
            self._observer.stop()
            self._observer.join(timeout=5)
            self._observer = None

    async def scan_existing(self) -> None:
        paths = [p for p in self.inbox.iterdir() if is_image(p)]
        for pair in pair_files(paths):
            await self._ingest(pair.front, pair.back)

    async def _run(self) -> None:
        last_activity = time.monotonic()
        while True:
            try:
                path = await asyncio.wait_for(self._queue.get(), timeout=self.flush_after)
            except TimeoutError:
                if time.monotonic() - last_activity >= self.flush_after:
                    for pair in self._pairer.flush():
                        await self._ingest(pair.front, pair.back)
                    last_activity = time.monotonic()
                continue

            key = str(path.resolve())
            if key in self._seen:
                continue
            if not await wait_until_stable(path, self.stable_seconds):
                log.warning("file never stabilized: %s", path)
                continue
            self._seen.add(key)
            last_activity = time.monotonic()
            for pair in self._pairer.push(path):
                await self._ingest(pair.front, pair.back)

    async def _ingest(self, front: Path, back: Path | None) -> None:
        front_key = str(front.resolve())
        if await self.repo.image_known(front_key):
            return
        if back and await self.repo.image_known(str(back.resolve())):
            back = None
        card_id = await self.repo.create_card(front, back)
        log.info("ingested card %s front=%s back=%s", card_id, front.name, back.name if back else None)
