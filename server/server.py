"""
聊天服务器核心模块
"""

import socket
import threading
from typing import Dict, Optional, List

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from common.protocol import Protocol, MessageType
from common.message import Message
from common.utils import get_local_ip, validate_username
from server.client_handler import ClientHandler


class ChatServer:
    """聊天服务器"""
    
    def __init__(self, host: str = "0.0.0.0", port: int = 9999):
        """
        初始化聊天服务器
        
        Args:
            host: 监听地址，默认所有接口
            port: 监听端口
        """
        self.host = host
        self.port = port
        self.socket: Optional[socket.socket] = None
        self.running = False
        
        # 在线客户端 {username: ClientHandler}
        self.clients: Dict[str, ClientHandler] = {}
        self.clients_lock = threading.Lock()
        
        # 文件传输记录 {file_id: (sender, target)}
        self.file_transfers: Dict[str, tuple] = {}
    
    @property
    def online_users(self) -> List[str]:
        """获取在线用户列表"""
        with self.clients_lock:
            return list(self.clients.keys())
    
    def start(self):
        """启动服务器"""
        try:
            self.socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.socket.bind((self.host, self.port))
            self.socket.listen(50)
            self.running = True
            
            local_ip = get_local_ip()
            print("=" * 50)
            print("        网络聊天服务器已启动")
            print("=" * 50)
            print(f"  监听地址: {self.host}:{self.port}")
            print(f"  局域网IP: {local_ip}:{self.port}")
            print("=" * 50)
            print("  等待客户端连接...")
            print()
            
            self._accept_loop()
            
        except OSError as e:
            print(f"[Server] 启动失败: {e}")
            raise
        finally:
            self.stop()
    
    def _accept_loop(self):
        """接受客户端连接的主循环"""
        while self.running:
            try:
                self.socket.settimeout(1.0)
                try:
                    client_socket, address = self.socket.accept()
                except socket.timeout:
                    continue
                
                # 创建客户端处理器
                handler = ClientHandler(
                    client_socket=client_socket,
                    address=address,
                    on_message=self._on_client_message,
                    on_disconnect=self._on_client_disconnect
                )
                handler.start()
                
            except Exception as e:
                if self.running:
                    print(f"[Server] 接受连接时发生错误: {e}")
    
    def _on_client_message(self, handler: ClientHandler, message: Message):
        """处理客户端消息"""
        msg_type = message.msg_type
        
        if msg_type == MessageType.USER_LOGIN:
            self._handle_login(handler, message)
        elif msg_type == MessageType.USER_LOGOUT:
            self._handle_logout(handler)
        elif msg_type == MessageType.USER_LIST:
            self._handle_user_list(handler)
        elif msg_type == MessageType.BROADCAST_MSG:
            self._handle_broadcast(handler, message)
        elif msg_type == MessageType.PRIVATE_MSG:
            self._handle_private_message(handler, message)
        elif msg_type == MessageType.FILE_START:
            self._handle_file_start(handler, message)
        elif msg_type == MessageType.FILE_DATA:
            self._handle_file_data(handler, message)
        elif msg_type == MessageType.FILE_END:
            self._handle_file_end(handler, message)
        elif msg_type in (MessageType.VOICE_START, MessageType.VOICE_DATA, MessageType.VOICE_END):
            self._handle_voice(handler, message)
        elif msg_type == MessageType.HEARTBEAT:
            # 心跳包，回复ACK
            handler.send_message(MessageType.ACK, {"type": "heartbeat"})

    def _forward_to_target(self, sender: str, target: str, data: bytes):
        """按 target 转发给客户端（all: 广播给除发送者外所有人；否则私发给目标用户）。"""
        if target == "all":
            with self.clients_lock:
                for username, client in self.clients.items():
                    if username != sender:
                        client.send(data)
            return

        with self.clients_lock:
            target_handler = self.clients.get(target)
        if target_handler:
            target_handler.send(data)
        else:
            # 语音/文件等实时数据：目标不在线直接忽略（或可回错误）
            pass

    def _handle_voice(self, handler: ClientHandler, message: Message):
        """处理语音消息：原样转发 payload。"""
        payload = message.payload if isinstance(message.payload, dict) else {}
        sender = handler.username
        target = payload.get("to", "all")

        data = Protocol.pack_message(message.msg_type, payload)
        self._forward_to_target(sender, target, data)
    
    def _handle_login(self, handler: ClientHandler, message: Message):
        """处理用户登录"""
        username = handler.username
        
        # 验证用户名
        valid, error = validate_username(username)
        if not valid:
            handler.send_error(error)
            handler.username = None
            return
        
        # 检查用户名是否已存在
        with self.clients_lock:
            if username in self.clients:
                handler.send_error("用户名已被使用")
                handler.username = None
                return
            
            # 注册用户
            self.clients[username] = handler
        
        print(f"[Server] 用户 {username} 登录成功，当前在线: {len(self.clients)}")
        
        # 发送登录成功确认
        handler.send_message(MessageType.ACK, {"type": "login", "username": username})
        
        # 发送当前用户列表
        handler.send_user_list(self.online_users)
        
        # 广播新用户加入
        self._broadcast_user_join(username, exclude=username)
    
    def _handle_logout(self, handler: ClientHandler):
        """处理用户登出"""
        handler.stop()
    
    def _handle_user_list(self, handler: ClientHandler):
        """处理用户列表请求"""
        handler.send_user_list(self.online_users)
    
    def _handle_broadcast(self, handler: ClientHandler, message: Message):
        """处理广播消息"""
        sender = handler.username
        content = message.content
        
        print(f"[Server] {sender} 广播: {content[:50]}...")
        
        # 构建消息
        payload = {
            "from": sender,
            "to": "all",
            "content": content
        }
        data = Protocol.pack_message(MessageType.BROADCAST_MSG, payload)
        
        # 广播给所有用户（包括发送者）
        with self.clients_lock:
            for username, client in self.clients.items():
                client.send(data)
    
    def _handle_private_message(self, handler: ClientHandler, message: Message):
        """处理私聊消息"""
        sender = handler.username
        target = message.target
        content = message.content
        
        print(f"[Server] {sender} -> {target}: {content[:30]}...")
        
        # 查找目标用户
        with self.clients_lock:
            target_handler = self.clients.get(target)
        
        if not target_handler:
            handler.send_error(f"用户 {target} 不在线")
            return
        
        # 构建消息
        payload = {
            "from": sender,
            "to": target,
            "content": content
        }
        data = Protocol.pack_message(MessageType.PRIVATE_MSG, payload)
        
        # 发送给目标用户
        target_handler.send(data)
        
        # 也发送给发送者（确认发送成功）
        handler.send(data)
    
    def _handle_file_start(self, handler: ClientHandler, message: Message):
        """处理文件传输开始"""
        payload = message.payload
        sender = handler.username
        target = payload.get("to", "all")
        file_id = payload.get("file_id")
        filename = payload.get("filename")
        filesize = payload.get("filesize")
        
        print(f"[Server] {sender} 开始发送文件: {filename} ({filesize} bytes) -> {target}")
        
        # 记录文件传输
        self.file_transfers[file_id] = (sender, target)
        
        # 转发文件开始消息
        data = Protocol.pack_message(MessageType.FILE_START, payload)
        
        if target == "all":
            # 广播
            with self.clients_lock:
                for username, client in self.clients.items():
                    if username != sender:
                        client.send(data)
        else:
            # 私发
            with self.clients_lock:
                target_handler = self.clients.get(target)
            if target_handler:
                target_handler.send(data)
            else:
                handler.send_error(f"用户 {target} 不在线")
    
    def _handle_file_data(self, handler: ClientHandler, message: Message):
        """处理文件数据块"""
        payload = message.payload
        file_id = payload.get("file_id")
        
        # 获取传输信息
        transfer_info = self.file_transfers.get(file_id)
        if not transfer_info:
            return
        
        sender, target = transfer_info
        
        # 转发数据块
        data = Protocol.pack_message(MessageType.FILE_DATA, payload)
        
        if target == "all":
            with self.clients_lock:
                for username, client in self.clients.items():
                    if username != sender:
                        client.send(data)
        else:
            with self.clients_lock:
                target_handler = self.clients.get(target)
            if target_handler:
                target_handler.send(data)
    
    def _handle_file_end(self, handler: ClientHandler, message: Message):
        """处理文件传输结束"""
        payload = message.payload
        file_id = payload.get("file_id")
        
        # 获取传输信息
        transfer_info = self.file_transfers.pop(file_id, None)
        if not transfer_info:
            return
        
        sender, target = transfer_info
        
        print(f"[Server] {sender} 文件传输完成: {file_id}")
        
        # 转发结束消息
        data = Protocol.pack_message(MessageType.FILE_END, payload)
        
        if target == "all":
            with self.clients_lock:
                for username, client in self.clients.items():
                    if username != sender:
                        client.send(data)
        else:
            with self.clients_lock:
                target_handler = self.clients.get(target)
            if target_handler:
                target_handler.send(data)
    
    def _on_client_disconnect(self, handler: ClientHandler):
        """处理客户端断开连接"""
        username = handler.username
        if not username:
            return
        
        # 移除用户
        with self.clients_lock:
            if username in self.clients:
                del self.clients[username]
        
        print(f"[Server] 用户 {username} 已断开，当前在线: {len(self.clients)}")
        
        # 广播用户离开
        self._broadcast_user_leave(username)
    
    def _broadcast_user_join(self, username: str, exclude: str = None):
        """广播用户加入通知"""
        payload = {"username": username}
        data = Protocol.pack_message(MessageType.USER_JOIN, payload)
        
        with self.clients_lock:
            for uname, client in self.clients.items():
                if uname != exclude:
                    client.send(data)
    
    def _broadcast_user_leave(self, username: str):
        """广播用户离开通知"""
        payload = {"username": username}
        data = Protocol.pack_message(MessageType.USER_LEAVE, payload)
        
        with self.clients_lock:
            for client in self.clients.values():
                client.send(data)
    
    def broadcast(self, content: str, sender: str = "系统"):
        """服务器广播消息"""
        payload = {
            "from": sender,
            "to": "all",
            "content": content
        }
        data = Protocol.pack_message(MessageType.BROADCAST_MSG, payload)
        
        with self.clients_lock:
            for client in self.clients.values():
                client.send(data)
    
    def stop(self):
        """停止服务器"""
        if not self.running:
            return
        
        print("\n[Server] 正在关闭服务器...")
        self.running = False
        
        # 通知所有客户端
        self.broadcast("服务器即将关闭")
        
        # 关闭所有客户端连接
        with self.clients_lock:
            for client in list(self.clients.values()):
                try:
                    client.stop()
                except:
                    pass
            self.clients.clear()
        
        # 关闭服务器socket
        if self.socket:
            try:
                self.socket.close()
            except:
                pass
        
        print("[Server] 服务器已关闭")


def main():
    """服务器入口函数"""
    import argparse
    
    parser = argparse.ArgumentParser(description="网络聊天服务器")
    parser.add_argument("-H", "--host", default="0.0.0.0", help="监听地址")
    parser.add_argument("-p", "--port", type=int, default=9999, help="监听端口")
    args = parser.parse_args()
    
    server = ChatServer(host=args.host, port=args.port)
    
    try:
        server.start()
    except KeyboardInterrupt:
        print("\n收到中断信号")
    finally:
        server.stop()


if __name__ == "__main__":
    main()
