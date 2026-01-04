"""
客户端连接处理模块
"""

import socket
import threading
import base64
from typing import Optional, Callable, TYPE_CHECKING

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from common.protocol import Protocol, MessageType
from common.message import Message
from common.file_handler import FileHandler


class ClientHandler(threading.Thread):
    """客户端连接处理器（每个客户端一个线程）"""
    
    def __init__(self, client_socket: socket.socket, address: tuple,
                 on_message: Callable, on_disconnect: Callable):
        """
        初始化客户端处理器
        
        Args:
            client_socket: 客户端socket
            address: 客户端地址 (ip, port)
            on_message: 消息回调函数
            on_disconnect: 断开连接回调函数
        """
        super().__init__(daemon=True)
        self.socket = client_socket
        self.address = address
        self.on_message = on_message
        self.on_disconnect = on_disconnect
        
        self.username: Optional[str] = None
        self.running = False
        self.file_handler = FileHandler()
        
        # 接收缓冲区
        self._buffer = b''
    
    @property
    def is_logged_in(self) -> bool:
        """是否已登录"""
        return self.username is not None
    
    def run(self):
        """线程主循环：接收并处理消息"""
        self.running = True
        print(f"[Handler] 客户端已连接: {self.address}")
        
        try:
            while self.running:
                # 接收数据
                try:
                    data = self.socket.recv(4096)
                    if not data:
                        break
                    
                    self._buffer += data
                    self._process_buffer()
                    
                except socket.timeout:
                    continue
                except ConnectionResetError:
                    break
                    
        except Exception as e:
            print(f"[Handler] 处理客户端 {self.address} 时发生错误: {e}")
        finally:
            self.stop()
    
    def _process_buffer(self):
        """处理接收缓冲区中的消息"""
        while len(self._buffer) >= Protocol.HEADER_SIZE:
            # 解析头部
            msg_type, payload_len = Protocol.unpack_header(self._buffer)
            
            if msg_type is None:
                # 无效数据，丢弃一个字节继续查找
                self._buffer = self._buffer[1:]
                continue
            
            # 检查是否有完整的消息
            total_len = Protocol.HEADER_SIZE + payload_len
            if len(self._buffer) < total_len:
                break  # 等待更多数据
            
            # 提取完整消息
            payload_data = self._buffer[Protocol.HEADER_SIZE:total_len]
            self._buffer = self._buffer[total_len:]
            
            # 解析载荷
            payload = Protocol.unpack_payload(payload_data, msg_type)
            
            # 处理消息
            self._handle_message(msg_type, payload)
    
    def _handle_message(self, msg_type: MessageType, payload):
        """处理单条消息"""
        # 创建消息对象
        message = Message.from_payload(msg_type, payload)
        
        # 如果未登录，只处理登录消息
        if not self.is_logged_in:
            if msg_type == MessageType.USER_LOGIN:
                self.username = payload.get("username", "")
                print(f"[Handler] 用户登录: {self.username} from {self.address}")
            else:
                # 未登录时忽略其他消息
                return
        
        # 设置发送者
        message.sender = self.username
        
        # 回调处理消息
        self.on_message(self, message)
    
    def send(self, data: bytes) -> bool:
        """
        发送数据到客户端
        
        Args:
            data: 已打包的消息数据
        
        Returns:
            是否发送成功
        """
        if not self.running:
            return False
        
        try:
            self.socket.sendall(data)
            return True
        except Exception as e:
            print(f"[Handler] 发送数据到 {self.username} 失败: {e}")
            return False
    
    def send_message(self, msg_type: MessageType, payload) -> bool:
        """发送消息"""
        data = Protocol.pack_message(msg_type, payload)
        return self.send(data)
    
    def send_text(self, sender: str, content: str, is_private: bool = False) -> bool:
        """发送文本消息"""
        payload = {
            "from": sender,
            "to": self.username if is_private else "all",
            "content": content
        }
        msg_type = MessageType.PRIVATE_MSG if is_private else MessageType.BROADCAST_MSG
        return self.send_message(msg_type, payload)
    
    def send_user_list(self, users: list) -> bool:
        """发送用户列表"""
        data = Protocol.create_user_list_message(users)
        return self.send(data)
    
    def send_user_join(self, username: str) -> bool:
        """发送用户加入通知"""
        payload = {"username": username}
        return self.send_message(MessageType.USER_JOIN, payload)
    
    def send_user_leave(self, username: str) -> bool:
        """发送用户离开通知"""
        payload = {"username": username}
        return self.send_message(MessageType.USER_LEAVE, payload)
    
    def send_error(self, error: str) -> bool:
        """发送错误消息"""
        data = Protocol.create_error_message(error)
        return self.send(data)
    
    def stop(self):
        """停止处理器"""
        if not self.running:
            return
        
        self.running = False
        username = self.username
        
        try:
            self.socket.close()
        except:
            pass
        
        print(f"[Handler] 客户端断开: {username or self.address}")
        
        # 回调通知断开连接
        if username:
            self.on_disconnect(self)
