"""Top-level entrypoint to start the GUI chat client.

Usage:
  python run_client_gui.py
  python run_client_gui.py -s 127.0.0.1 -p 9999 -u alice
"""

from client.gui import main


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="网络聊天客户端(图形界面)")
    parser.add_argument("-s", "--server", default="127.0.0.1", help="服务器地址")
    parser.add_argument("-p", "--port", type=int, default=9999, help="服务器端口")
    parser.add_argument("-u", "--username", default="", help="用户名")
    args = parser.parse_args()

    main(host=args.server, port=args.port, username=args.username)
