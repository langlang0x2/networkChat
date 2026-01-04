#!/usr/bin/env python3
"""
命令行聊天客户端
"""

import sys
import os
import threading

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from client.client import ChatClient
from common.message import Message
from common.protocol import MessageType


class CLIClient:
    """命令行客户端"""
    
    def __init__(self):
        self.client = ChatClient()
        self.running = False
        
        # 设置回调
        self.client.on_message = self.on_message
        self.client.on_user_list = self.on_user_list
        self.client.on_error = self.on_error
        self.client.on_disconnect = self.on_disconnect
        self.client.on_file_progress = self.on_file_progress
        self.client.on_file_complete = self.on_file_complete
    
    def start(self, host: str, port: int, username: str):
        """启动客户端"""
        print(f"正在连接到 {host}:{port}...")
        
        if not self.client.connect(host, port, username):
            print("连接失败")
            return
        
        print(f"连接成功！欢迎 {username}")
        print("=" * 50)
        print("命令说明:")
        print("  直接输入消息发送广播")
        print("  @用户名 消息    - 发送私聊")
        print("  /users         - 查看在线用户")
        print("  /file 文件路径  - 发送文件")
        print("  /quit          - 退出")
        print("=" * 50)
        
        self.running = True
        self.input_loop()
    
    def input_loop(self):
        """输入处理循环"""
        while self.running and self.client.connected:
            try:
                user_input = input()
                if not user_input:
                    continue
                
                self.handle_input(user_input)
                
            except EOFError:
                break
            except KeyboardInterrupt:
                break
        
        self.client.disconnect()
        print("\n已断开连接")
    
    def handle_input(self, user_input: str):
        """处理用户输入"""
        user_input = user_input.strip()
        
        if user_input.startswith("/"):
            # 命令
            parts = user_input.split(maxsplit=1)
            cmd = parts[0].lower()
            arg = parts[1] if len(parts) > 1 else ""
            
            if cmd == "/quit" or cmd == "/exit":
                self.running = False
            elif cmd == "/users":
                self.client.request_user_list()
            elif cmd == "/file":
                if arg:
                    self.send_file(arg)
                else:
                    print("用法: /file <文件路径>")
            elif cmd == "/help":
                self.show_help()
            else:
                print(f"未知命令: {cmd}")
        
        elif user_input.startswith("@"):
            # 私聊
            parts = user_input.split(maxsplit=1)
            if len(parts) >= 2:
                target = parts[0][1:]  # 去掉@
                content = parts[1]
                self.client.send_private(target, content)
            else:
                print("用法: @用户名 消息内容")
        
        else:
            # 广播
            self.client.send_broadcast(user_input)
    
    def send_file(self, file_path: str):
        """发送文件"""
        if not os.path.exists(file_path):
            print(f"文件不存在: {file_path}")
            return
        
        print(f"开始发送文件: {file_path}")
        if self.client.send_file(file_path):
            print("文件发送中...")
        else:
            print("文件发送失败")
    
    def show_help(self):
        """显示帮助"""
        print("命令列表:")
        print("  /users  - 查看在线用户")
        print("  /file   - 发送文件")
        print("  /quit   - 退出")
        print("  /help   - 显示帮助")
    
    # === 回调函数 ===
    
    def on_message(self, message: Message):
        """收到消息"""
        print(message.to_display_string())
    
    def on_user_list(self, users: list):
        """收到用户列表"""
        print(f"在线用户 ({len(users)}): {', '.join(users)}")
    
    def on_error(self, error: str):
        """收到错误"""
        print(f"[错误] {error}")
    
    def on_disconnect(self):
        """断开连接"""
        self.running = False
        print("[系统] 与服务器的连接已断开")
    
    def on_file_progress(self, info):
        """文件进度"""
        print(f"\r文件传输进度: {info.filename} - {info.progress_percent}", end="", flush=True)
    
    def on_file_complete(self, info):
        """文件完成"""
        print(f"\n文件接收完成: {info.file_path}")


def main():
    """命令行客户端入口"""
    import argparse
    
    parser = argparse.ArgumentParser(description="网络聊天客户端(命令行版)")
    parser.add_argument("-s", "--server", default="127.0.0.1", help="服务器地址")
    parser.add_argument("-p", "--port", type=int, default=9999, help="服务器端口")
    parser.add_argument("-u", "--username", help="用户名")
    args = parser.parse_args()
    
    # 获取用户名
    username = args.username
    if not username:
        username = input("请输入用户名: ").strip()
        if not username:
            print("用户名不能为空")
            return
    
    cli = CLIClient()
    
    try:
        cli.start(args.server, args.port, username)
    except KeyboardInterrupt:
        print("\n收到中断信号")
    except Exception as e:
        print(f"错误: {e}")


if __name__ == "__main__":
    main()
