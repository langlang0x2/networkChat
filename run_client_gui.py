"""Top-level entrypoint to start the GUI chat client (PySide6).

Usage:
  python run_client_gui.py
  python run_client_gui.py -s 127.0.0.1 -p 9999 -u alice
"""

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="网络聊天客户端(图形界面)")
    parser.add_argument("-s", "--server", default="127.0.0.1", help="服务器地址")
    parser.add_argument("-p", "--port", type=int, default=9999, help="服务器端口")
    parser.add_argument("-u", "--username", default="", help="用户名")
    args = parser.parse_args()

    try:
      from client.gui_qt import main
    except Exception as e:
      raise SystemExit(
        "无法启动 PySide6 GUI。\n"
        "- 请使用 Python 3.12/3.11 环境安装 PySide6（当前 Python 3.13 通常无法安装）。\n"
        "- 例如（conda）：conda create -n networkchat-qt python=3.12 -y\n"
        "  然后：python -m pip install PySide6 Pillow\n"
        f"\n原始错误: {e}"
      )

    main(host=args.server, port=args.port, username=args.username)
