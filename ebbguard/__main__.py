from argparse import ArgumentParser
from pathlib import Path

from .httpd import server


def main():
    parser = ArgumentParser(description='启动退潮过载演练服务')
    parser.add_argument('--port', type=int, default=8786, help='本机 HTTP 端口')
    parser.add_argument('--data', type=Path, default=Path('.ebbguard/ebb-workbench.sqlite3'), help='演练目录文件')
    args = parser.parse_args()
    with server('127.0.0.1', args.port, args.data) as instance:
        print(f'退潮运行于 http://127.0.0.1:{instance.server_port}', flush=True)
        try:
            instance.serve_forever()
        except KeyboardInterrupt:
            return


if __name__ == '__main__':
    main()
