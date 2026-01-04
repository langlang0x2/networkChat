#!/usr/bin/env python3
"""
网络聊天服务器入口
"""

import sys
import os

# 添加项目根目录到路径
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server.server import ChatServer


def main():
    """服务器入口函数"""
    import argparse
    
    parser = argparse.ArgumentParser(description="网络聊天服务器")
    parser.add_argument("-H", "--host", default="0.0.0.0", help="监听地址 (默认: 0.0.0.0)")
    parser.add_argument("-p", "--port", type=int, default=9999, help="监听端口 (默认: 9999)")
    args = parser.parse_args()
    
    server = ChatServer(host=args.host, port=args.port)
    
    try:
        server.start()
    except KeyboardInterrupt:
        print("\n收到中断信号")
    except Exception as e:
        print(f"服务器错误: {e}")
    finally:
        server.stop()


if __name__ == "__main__":
    main()
