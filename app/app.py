import argparse
import json
import sqlite3
import sys
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from lexicon import find_terms
from share_connection import Connection, TranslationError, prompt_connection
from tag_translation import TagTranslationError, translate_with_tags
from translation_prompts import (
    QUICK_FORMAT, STYLE_RULES, TranslationResultError, read_result, translation_prompt,
)
from visual_requirements import apply_canvas, apply_sitting_pose, request_canvas


ROOT = Path(__file__).resolve().parent
LEXICON = ROOT / 'lexicon.sqlite3'
WEB = ROOT / 'web'
MAX_SOURCE = 6000
MAX_NOTES = 4000
MAX_BODY = 128 * 1024

ASSETS = {
    '/': ('index.html', 'text/html; charset=utf-8'),
    '/style.css': ('style.css', 'text/css; charset=utf-8'),
    '/app.js': ('app.js', 'text/javascript; charset=utf-8'),
}


def translate(connection: Connection, source: str, notes: str, mode: str, style: str = 'faithful') -> dict:
    if mode == 'assisted':
        return translate_with_tags(LEXICON, source, notes, connection.ask_json, style)

    terms = find_terms(LEXICON, source, notes)
    canvas, _ = request_canvas(source, notes)
    scene = {
        '中文原文': source,
        '本次补充说明': notes,
        '词库候选': terms,
    }
    if canvas:
        scene['已确认画幅'] = canvas
    raw = connection.ask_json(translation_prompt(style) + '\n' + QUICK_FORMAT, scene)
    _, result = read_result(raw, style)
    apply_canvas(result, canvas)
    apply_sitting_pose(result, source, notes)
    return {**result, 'lookup': [{
        'concept': '快速翻译的词库候选',
        'polarity': 'positive',
        'queries': [],
        'candidates': terms,
        'selected': [],
    }] if terms else []}


class TranslationHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def send_bytes(self, status: int, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', (
            "default-src 'none'; script-src 'self'; style-src 'self'; "
            "connect-src 'self'; img-src 'self'; frame-ancestors 'none'; base-uri 'none'; "
            "form-action 'self'"
        ))
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, status: int, body: dict) -> None:
        self.send_bytes(status, 'application/json; charset=utf-8',
                        json.dumps(body, ensure_ascii=False).encode('utf-8'))

    @property
    def local_host(self) -> str:
        return f'127.0.0.1:{self.server.server_port}'

    def do_GET(self):
        asset = ASSETS.get(self.path)
        if self.headers.get('Host') != self.local_host or not asset:
            self.send_json(HTTPStatus.NOT_FOUND, {'error': '找不到页面。'})
            return
        filename, media_type = asset
        self.send_bytes(HTTPStatus.OK, media_type, (WEB / filename).read_bytes())

    def do_POST(self):
        if self.path != '/api/translate':
            self.send_json(HTTPStatus.NOT_FOUND, {'error': '找不到此接口。'})
            return
        if (self.headers.get('Host') != self.local_host or
                self.headers.get('Origin') not in (None, f'http://{self.local_host}')):
            self.send_json(HTTPStatus.FORBIDDEN, {'error': '请从本地翻译器页面发起请求。'})
            return
        if self.headers.get_content_type() != 'application/json':
            self.send_json(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, {'error': '请求格式错误。'})
            return
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= MAX_BODY:
                raise ValueError
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError
            source, notes = data.get('source', ''), data.get('notes', '')
            mode = data.get('mode', 'quick')
            style = data.get('style', 'faithful')
            if (not isinstance(source, str) or not isinstance(notes, str) or
                    mode not in ('quick', 'assisted') or not isinstance(style, str) or style not in STYLE_RULES):
                raise ValueError
        except (ValueError, UnicodeError):
            self.send_json(HTTPStatus.BAD_REQUEST, {'error': '请求格式错误或文本过长。'})
            return
        source, notes = source.strip(), notes.strip()
        if not source or len(source) > MAX_SOURCE or len(notes) > MAX_NOTES:
            self.send_json(HTTPStatus.BAD_REQUEST, {'error': '请填写原文，并检查两个输入框的字数。'})
            return
        try:
            result = translate(self.server.connection, source, notes, mode, style)
        except (TranslationError, TranslationResultError, TagTranslationError) as exc:
            self.send_json(HTTPStatus.BAD_GATEWAY, {'error': str(exc)})
        except (OSError, sqlite3.Error, ValueError):
            self.send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {'error': '读取本地词库失败。'})
        else:
            self.send_json(HTTPStatus.OK, result)


def main() -> int:
    parser = argparse.ArgumentParser(description='生图翻译器 · Windows 分享版')
    parser.add_argument('--port', type=int, default=0)
    parser.add_argument('--no-browser', action='store_true')
    options = parser.parse_args()
    if not LEXICON.is_file():
        print('本地词库文件缺失，请先完整解压。', file=sys.stderr)
        return 1
    print('生图翻译器 · 分享版 1.1', flush=True)
    try:
        connection = prompt_connection()
    except (EOFError, KeyboardInterrupt):
        return 0
    except TranslationError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    with ThreadingHTTPServer(('127.0.0.1', options.port), TranslationHandler) as server:
        server.connection = connection
        url = f'http://127.0.0.1:{server.server_port}/'
        print(f'模型：{connection.model}\nLocal URL: {url}', flush=True)
        if not options.no_browser:
            webbrowser.open(url)
        print('关闭此窗口即可退出翻译器。', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
