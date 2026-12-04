"""API connection configured for a single run of the portable translator."""

import getpass
import ipaddress
import json
import re
import warnings
from dataclasses import dataclass, field
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


DEFAULT_URL = 'https://api.deepseek.com'
DEFAULT_MODEL = 'deepseek-flash'
CHAT_SUFFIX = '/chat/completions'
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
MODEL_PREFERENCE = ('deepseek-flash', 'deepseek-v4-flash', 'deepseek-chat', 'gpt-4o-mini')
NON_CHAT_MODELS = ('embedding', 'whisper', 'tts-', 'rerank', 'moderation', 'dall-e', 'image')
JSON_FENCE = re.compile(r'\A\s*```(?:json)?[ \t]*\r?\n(.*?)\r?\n[ \t]*```\s*\Z', re.IGNORECASE | re.DOTALL)


class TranslationError(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    """Keep the supplied credential on the endpoint selected by the user."""

    def redirect_request(self, request, file, code, message, headers, url):
        return None


@dataclass(frozen=True)
class Endpoints:
    chat: str
    models: str
    official_deepseek: bool
    loopback: bool


def parse_endpoints(value: str) -> Endpoints:
    value = value.strip() or DEFAULT_URL
    if any(char.isspace() or ord(char) < 32 for char in value) or any(char in value for char in r'\?#'):
        raise TranslationError('请提供完整的 API 地址，地址中不要包含空格、查询参数或片段。')
    try:
        parsed = urlsplit(value)
        host, port = parsed.hostname, parsed.port
    except ValueError:
        raise TranslationError('API 地址的主机名或端口格式有误。') from None
    if not host or parsed.scheme not in ('https', 'http') or parsed.username is not None or parsed.password is not None:
        raise TranslationError('API 地址应以 https:// 或 http:// 开头，且不能包含用户名或密钥。')
    if port == 0:
        raise TranslationError('API 地址的端口应为 1 到 65535。')
    try:
        loopback = ipaddress.ip_address(host).is_loopback
    except ValueError:
        loopback = host == 'localhost'
    if parsed.scheme == 'http' and not loopback:
        raise TranslationError('远程 API 地址请使用 HTTPS。本机接口可以使用 HTTP。')

    path = parsed.path.rstrip('/')
    official = host == 'api.deepseek.com' and parsed.scheme == 'https' and port in (None, 443)
    if path.endswith(CHAT_SUFFIX):
        path = path[:-len(CHAT_SUFFIX)]
    elif CHAT_SUFFIX in path or path.endswith(('/models', '/responses')):
        raise TranslationError('请填写 API 基础地址，或完整的 /chat/completions 地址。')
    elif not path and not official:
        path = '/v1'
    return Endpoints(
        chat=urlunsplit((parsed.scheme, parsed.netloc, path + CHAT_SUFFIX, '', '')),
        models=urlunsplit((parsed.scheme, parsed.netloc, path + '/models', '', '')),
        official_deepseek=official,
        loopback=loopback,
    )


def load_json(response):
    data = response.read(MAX_RESPONSE_BYTES + 1)
    if len(data) > MAX_RESPONSE_BYTES:
        raise TranslationError('API 返回的数据过大。')
    try:
        return json.loads(data)
    except (ValueError, UnicodeError):
        raise TranslationError('API 返回了无法解析的响应，请检查地址和模型。') from None


def unsupported_json_mode(error: HTTPError) -> bool:
    if error.code not in (400, 422):
        return False
    try:
        data = error.read(16384).decode('utf-8', errors='replace').casefold()
    except (OSError, ValueError):
        return False
    names_field = any(name in data for name in ('response_format', 'json_object', 'json mode'))
    explicit = any(reason in data for reason in (
        'not support', 'does not support', 'unsupported', 'only support', 'unknown',
        'unrecognized', 'unexpected', 'not allowed', 'not available', 'extra_forbidden',
        'extra inputs', '不支持', '不允许',
    ))
    return names_field and explicit


def http_error_message(code: int) -> str:
    messages = {
        400: 'API 拒绝请求，请核对模型和该接口支持的请求格式。',
        401: 'API 验证失败，请关闭启动窗口，重新输入正确的密钥。',
        402: 'API 账户可能没有可用额度，请在服务商处检查。',
        403: '当前密钥没有调用这个 API 或模型的权限。',
        404: '找不到 API 接口或模型，请核对 URL 和模型 ID。',
        429: 'API 请求太频繁或超出限额，请稍后重试。',
    }
    if 300 <= code < 400:
        return 'API 地址发生跳转，请在启动时输入它直接接受请求的地址。'
    return messages.get(code, f'API 请求失败（HTTP {code}）。')


@dataclass
class Connection:
    endpoints: Endpoints
    model: str
    key: str = field(repr=False)
    supports_json_mode: bool = True
    _opener: object = field(init=False, repr=False)

    def __post_init__(self):
        handlers = [NoRedirect()]
        if self.endpoints.loopback:
            handlers.append(ProxyHandler({}))
        self._opener = build_opener(*handlers)

    def _request(self, url: str, payload: dict | None = None) -> Request:
        data = json.dumps(payload, ensure_ascii=False).encode('utf-8') if payload is not None else None
        headers = {'Authorization': f'Bearer {self.key}', 'Accept': 'application/json'}
        if data is not None:
            headers['Content-Type'] = 'application/json'
        return Request(url, data=data, headers=headers)

    def list_models(self) -> list[str]:
        try:
            with self._opener.open(self._request(self.endpoints.models), timeout=5) as response:
                result = load_json(response)
        except HTTPError as error:
            error.close()
            return []
        except (OSError, TranslationError, ValueError):
            return []

        identities = result.get('data') if isinstance(result, dict) else None
        if not isinstance(identities, list):
            return []
        ids = []
        for item in identities:
            name = item.get('id') if isinstance(item, dict) else None
            if not isinstance(name, str) or not valid_model(name):
                continue
            if name == self.key or (len(self.key) >= 8 and self.key in name):
                continue
            ids.append(name)
        return list(dict.fromkeys(ids))

    def ask_json(self, system_prompt: str, values: dict) -> str:
        payload = {
            'model': self.model,
            'messages': [
                {'role': 'system', 'content': system_prompt},
                {'role': 'user', 'content': json.dumps(values, ensure_ascii=False)},
            ],
            'stream': False,
        }
        if self.endpoints.official_deepseek:
            payload.update(thinking={'type': 'disabled'}, max_tokens=8192)
        json_mode = self.supports_json_mode
        if json_mode:
            payload['response_format'] = {'type': 'json_object'}
        else:
            request_plain_json(payload)
        try:
            try:
                result = self._complete(payload)
            except HTTPError as error:
                if not json_mode or not unsupported_json_mode(error):
                    raise
                error.close()
                self.supports_json_mode = False
                request_plain_json(payload)
                result = self._complete(payload)
        except HTTPError as error:
            error.close()
            raise TranslationError(http_error_message(error.code)) from None
        except (URLError, TimeoutError, OSError, ValueError):
            raise TranslationError('连接 API 失败，请检查地址、代理设置或服务状态。') from None

        choices = result.get('choices') if isinstance(result, dict) else None
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise TranslationError('API 没有返回聊天结果，请确认地址和模型提供聊天完成接口。')
        choice = choices[0]
        if choice.get('finish_reason') == 'content_filter':
            raise TranslationError('这次请求被 API 服务商的内容检查拦截。')
        if choice.get('finish_reason') == 'length':
            raise TranslationError('模型返回的内容超出单次输出长度，请缩短或分段翻译。')
        message = choice.get('message')
        content = message.get('content') if isinstance(message, dict) else None
        if isinstance(content, list):
            content = '\n'.join(
                part['text'] for part in content if isinstance(part, dict)
                and part.get('type') in ('text', 'output_text') and isinstance(part.get('text'), str)
            )
        if not isinstance(content, str) or not content.strip():
            raise TranslationError('模型没有返回译文，请换用支持文本输出的聊天模型。')
        content = content.strip()
        wrapped = JSON_FENCE.fullmatch(content)
        return wrapped.group(1).strip() if wrapped else content

    def _complete(self, payload: dict):
        with self._opener.open(self._request(self.endpoints.chat, payload), timeout=90) as response:
            return load_json(response)


def request_plain_json(payload: dict) -> None:
    payload.pop('response_format', None)
    payload['messages'][0]['content'] += '\n请只返回一个有效的 JSON 对象，省略 Markdown 代码围栏和解释。'


def valid_model(model: str) -> bool:
    return 0 < len(model) <= 200 and all(char.isprintable() and not char.isspace() for char in model)


def choose_model(ids: list[str]) -> str:
    models = [name for name in ids if not any(kind in name.casefold() for kind in NON_CHAT_MODELS)]
    if not models:
        while True:
            choice = input('未取得聊天模型列表，请输入服务商提供的模型 ID：').strip()
            if valid_model(choice):
                return choice
            print('模型 ID 不能为空或含有空格。')
    if len(models) == 1:
        return models[0]

    preferred = next((name for name in MODEL_PREFERENCE if name in models), models[0])
    shown = [preferred, *(name for name in models if name != preferred)][:8]
    print('可选聊天模型：')
    for index, name in enumerate(shown, start=1):
        print(f'  {index}. {name}')
    while True:
        choice = input(f'模型编号或模型 ID（回车使用 {preferred}）：').strip()
        if not choice:
            return preferred
        if choice.isdecimal() and len(choice) <= 2 and 1 <= int(choice) <= len(shown):
            return shown[int(choice) - 1]
        if valid_model(choice) and not choice.isdecimal():
            return choice
        print('请选择列表编号或输入完整模型 ID。')


def prompt_connection() -> Connection:
    while True:
        address = input(f'请输入 API URL（回车使用 {DEFAULT_URL}）：')
        try:
            endpoints = parse_endpoints(address)
            break
        except TranslationError as error:
            print(error)

    while True:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter('error', getpass.GetPassWarning)
                key = getpass.getpass('请输入 API Key（输入隐藏）：').strip()
        except getpass.GetPassWarning:
            raise TranslationError('无法隐藏密钥输入。请双击启动脚本，在命令窗口内输入密钥。') from None
        if key and key.isascii() and all(char.isprintable() and not char.isspace() for char in key):
            break
        print('API Key 不能为空或含有空格。')

    connection = Connection(endpoints, DEFAULT_MODEL, key)
    if not endpoints.official_deepseek:
        print('正在读取服务商的模型列表……')
        connection.model = choose_model(connection.list_models())
    return connection
