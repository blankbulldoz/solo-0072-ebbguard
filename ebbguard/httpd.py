from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import sqlite3
from urllib.parse import urlsplit

from .identity import decode, encoded
from .input_fields import Invalid, Missing
from .routes import Api, PREFIX
from .webcontent import asset, reduction_packs, sample
from .workbench import Workbench


MAX_BODY = 16 * 1024 * 1024


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(20)

    def send(self, status, mime, content):
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(content)))
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Security-Policy', "default-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'")
        self.end_headers()
        self.wfile.write(content)

    def json(self, status, value):
        self.send(status, 'application/json; charset=utf-8', encoded(value))

    def do_GET(self):
        self.serve_request(False)

    def do_POST(self):
        self.serve_request(True)

    def serve_request(self, post):
        try:
            path = urlsplit(self.path).path
            if path.startswith(PREFIX):
                endpoint = path[len(PREFIX):]
                args = self.receive() if post else None
                status, result = self.server.api.post(endpoint, args) if post else self.server.api.get(endpoint)
                self.json(status, result)
            elif post:
                raise Missing('找不到指定的演练接口')
            else:
                self.send(200, *asset(path))
        except Invalid as exc:
            self.json(400, {'error': str(exc)})
        except Missing as exc:
            self.json(404, {'error': str(exc)})
        except sqlite3.OperationalError:
            self.json(503, {'error': '演练目录暂不可用，请稍后重试'})
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            self.close_connection = True

    def receive(self):
        if self.headers.get('Transfer-Encoding') or self.headers.get_content_type() != 'application/json':
            raise Invalid('请发送带长度的 application/json 请求')
        length = self.headers.get('Content-Length', '')
        if not length.isascii() or not length.isdecimal() or len(length) > 8:
            raise Invalid('请求长度不正确')
        length = int(length)
        if not 0 < length <= MAX_BODY:
            raise Invalid('JSON 体积须在 16 MiB 以内')
        return decode(self.rfile.read(length))


def server(host, port, database, *, handler=Handler):
    application = Workbench(database)
    instance = ThreadingHTTPServer((host, port), handler)
    instance.api = Api(application, sample, reduction_packs)
    return instance
