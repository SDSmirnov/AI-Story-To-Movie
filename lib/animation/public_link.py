"""Public HTTPS links to a few local files, open only while they are needed: OpenRouter takes reference audio by link."""
import hashlib
import json
import logging
import os
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Iterator

logger = logging.getLogger(__name__)

NGROK_ENV = 'AI_NGROK'  # the ngrok program, when the one on PATH is too old for the account
OPEN_SECONDS = 30


def link_name(file: Path) -> str:
    """The file's name in its link: its content's hash, so it cannot be guessed and is the same from run to run."""
    return hashlib.sha256(file.read_bytes()).hexdigest() + file.suffix


def _serve(files: dict[str, bytes]) -> ThreadingHTTPServer:
    """A local server of these files and nothing else."""
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self, body: bool = True) -> None:
            data = files.get(self.path.split('?')[0].lstrip('/'))
            self.send_response(404 if data is None else 200)
            self.send_header('Content-Type', 'audio/mpeg')
            self.send_header('Content-Length', str(len(data or b'')))
            self.end_headers()
            if body:
                self.wfile.write(data or b'')

        def do_HEAD(self) -> None:
            self.do_GET(body=False)

        def log_message(self, *args) -> None:
            logger.debug('public link: %s', args[0] % args[1:])

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def _tunnel_url(ngrok: subprocess.Popen, log: Path) -> str:
    """The address ngrok reports in its JSON log; RuntimeError with its own words when it gives none."""
    deadline, told = time.monotonic() + OPEN_SECONDS, []
    while time.monotonic() < deadline:
        ended = ngrok.poll() is not None  # before the read: what it wrote last is then in the log
        told = []
        for line in log.read_text(encoding='utf-8', errors='replace').splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                told.append(line.removeprefix('ERROR:').strip())
                continue
            if row.get('url', '').startswith('https://'):
                return row['url']
            if row.get('err') not in (None, '', '<nil>'):
                told.append(row['err'])
        if ended:
            break
        time.sleep(0.3)
    why = ' '.join(dict.fromkeys(filter(None, told)))[:400] or f'no answer in {OPEN_SECONDS} s'
    raise RuntimeError(f'ngrok opened no link: {why}\n   If it is too old: `ngrok update`, or point {NGROK_ENV} at a newer one')


@contextmanager
def public_links(files: list[Path]) -> Iterator[dict[Path, str]]:
    """{file: its HTTPS link}, alive inside the block; no file, no tunnel."""
    if not files:
        yield {}
        return
    names = {f: link_name(f) for f in files}
    server = _serve({name: f.read_bytes() for f, name in names.items()})
    ngrok = None
    try:
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / 'ngrok.log'
            with log.open('wb') as out:
                try:
                    ngrok = subprocess.Popen([os.getenv(NGROK_ENV) or 'ngrok', 'http', f'127.0.0.1:{server.server_port}',
                                              '--log', 'stdout', '--log-format', 'json'], stdout=out, stderr=out)
                except OSError as e:
                    raise RuntimeError(f'ngrok did not start ({e}): install it or set {NGROK_ENV}') from e
            base = _tunnel_url(ngrok, log)
            logger.info(f'🔗 {len(files)} file(s) under a public link while the clips are shot')
            yield {f: f'{base}/{name}' for f, name in names.items()}
    finally:
        if ngrok:
            ngrok.terminate()
            ngrok.wait(timeout=10)
        server.shutdown()
        server.server_close()
