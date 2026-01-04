"""
聊天客户端核心模块
"""

import socket
import threading
import base64
import time
from typing import Optional, Callable, List, Dict
from pathlib import Path

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from common.protocol import Protocol, MessageType
from common.message import Message
from common.file_handler import FileHandler, FileTransferInfo


class ChatClient:
    """聊天客户端"""
    
    def __init__(self):
        """初始化聊天客户端"""
        self.socket: Optional[socket.socket] = None
        self.username: Optional[str] = None
        self.connected = False
        self.logged_in = False
        
        # 在线用户列表
        self.online_users: List[str] = []
        
        # 接收线程
        self._recv_thread: Optional[threading.Thread] = None
        self._buffer = b''
        
        # 文件处理器
        self.file_handler = FileHandler()
        
        # 回调函数
        self.on_message: Optional[Callable[[Message], None]] = None
        self.on_user_list: Optional[Callable[[List[str]], None]] = None
        self.on_user_join: Optional[Callable[[str], None]] = None
        self.on_user_leave: Optional[Callable[[str], None]] = None
        self.on_error: Optional[Callable[[str], None]] = None
        self.on_disconnect: Optional[Callable[[], None]] = None
        self.on_file_start: Optional[Callable[[FileTransferInfo], None]] = None
        self.on_file_progress: Optional[Callable[[FileTransferInfo], None]] = None
        self.on_file_complete: Optional[Callable[[FileTransferInfo], None]] = None
        
        # 设置文件处理器回调
        self.file_handler.on_progress = self._on_file_progress
        self.file_handler.on_complete = self._on_file_complete
        self.file_handler.on_error = self._on_file_error
    
    def connect(self, host: str, port: int, username: str) -> bool:
        """
        连接到服务器
        
        Args:
            host: 服务器地址
            port: 服务器端口
            username: 用户名
        
        Returns:
            是否连接成功
        """
        try:
            self.socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.socket.settimeout(10)  # 连接超时
            self.socket.connect((host, port))
            self.socket.settimeout(None)  # 取消超时
            
            self.connected = True
            self.username = username
            
            # 启动接收线程
            self._recv_thread = threading.Thread(target=self._recv_loop, daemon=True)
            self._recv_thread.start()
            
            # 发送登录消息
            self._send_login()
            
            # 等待登录确认
            time.sleep(0.5)
            
            return self.connected
            
        except socket.timeout:
            self._handle_error("连接超时")
            return False
        except ConnectionRefusedError:
            self._handle_error("连接被拒绝，请检查服务器是否启动")
            return False
        except Exception as e:
            self._handle_error(f"连接失败: {e}")
            return False
    
    def disconnect(self):
        """断开连接"""
        if not self.connected:
            return
        
        # 发送登出消息
        if self.logged_in:
            try:
                data = Protocol.create_logout_message(self.username)
                self.socket.sendall(data)
            except:
                pass
        
        self.connected = False
        self.logged_in = False
        
        if self.socket:
            try:
                self.socket.close()
            except:
                pass
        
        if self.on_disconnect:
            self.on_disconnect()
    
    def _send_login(self):
        """发送登录消息"""
        data = Protocol.create_login_message(self.username)
        self._send(data)
    
    def _send(self, data: bytes) -> bool:
        """发送数据"""
        if not self.connected:
            return False
        
        try:
            self.socket.sendall(data)
            return True
        except Exception as e:
            self._handle_error(f"发送失败: {e}")
            return False
    
    def send_message(self, content: str, target: str = "all") -> bool:
        """
        发送文本消息
        
        Args:
            content: 消息内容
            target: 目标用户，"all" 表示广播
        
        Returns:
            是否发送成功
        """
        if not self.logged_in:
            return False
        
        data = Protocol.create_text_message(self.username, content, target)
        return self._send(data)
    
    def send_broadcast(self, content: str) -> bool:
        """发送广播消息"""
        return self.send_message(content, "all")
    
    def send_private(self, target: str, content: str) -> bool:
        """发送私聊消息"""
        return self.send_message(content, target)
    
    def send_file(self, file_path: str, target: str = "all") -> bool:
        """
        发送文件
        
        Args:
            file_path: 文件路径
            target: 目标用户
        
        Returns:
            是否开始发送
        """
        if not self.logged_in:
            return False
        
        # 准备文件
        info = self.file_handler.prepare_send(file_path, self.username, target)
        if not info:
            return False
        
        # 发送文件开始消息
        data = Protocol.create_file_start_message(
            sender=self.username,
            target=target,
            filename=info.filename,
            filesize=info.filesize,
            file_id=info.file_id,
            checksum=info.checksum
        )
        if not self._send(data):
            return False
        
        # 在新线程中发送文件数据
        thread = threading.Thread(
            target=self._send_file_data,
            args=(info,),
            daemon=True
        )
        thread.start()
        
        return True
    
    def _send_file_data(self, info: FileTransferInfo):
        """发送文件数据（在独立线程中）"""
        try:
            for chunk_index, data in self.file_handler.generate_file_chunks(info.file_id):
                if not self.connected:
                    break
                
                # 打包并发送数据块
                msg_data = Protocol.create_file_data_message(
                    file_id=info.file_id,
                    chunk_index=chunk_index,
                    data=data
                )
                self._send(msg_data)
                
                # 稍微延迟，避免发送过快
                time.sleep(0.01)
            
            # 发送文件结束消息
            end_data = Protocol.create_file_end_message(
                file_id=info.file_id,
                total_chunks=info.total_chunks
            )
            self._send(end_data)
            
        except Exception as e:
            self._handle_error(f"文件发送失败: {e}")
    
    def request_user_list(self):
        """请求在线用户列表"""
        data = Protocol.pack_message(MessageType.USER_LIST, {})
        self._send(data)
    
    def _recv_loop(self):
        """接收消息的主循环"""
        while self.connected:
            try:
                data = self.socket.recv(65536)
                if not data:
                    break
                
                self._buffer += data
                self._process_buffer()
                
            except socket.timeout:
                continue
            except ConnectionResetError:
                break
            except OSError:
                break
            except Exception as e:
                if self.connected:
                    self._handle_error(f"接收错误: {e}")
                break
        
        # 连接断开
        if self.connected:
            self.connected = False
            self.logged_in = False
            if self.on_disconnect:
                self.on_disconnect()
    
    def _process_buffer(self):
        """处理接收缓冲区"""
        while len(self._buffer) >= Protocol.HEADER_SIZE:
            msg_type, payload_len = Protocol.unpack_header(self._buffer)
            
            if msg_type is None:
                self._buffer = self._buffer[1:]
                continue
            
            total_len = Protocol.HEADER_SIZE + payload_len
            if len(self._buffer) < total_len:
                break
            
            payload_data = self._buffer[Protocol.HEADER_SIZE:total_len]
            self._buffer = self._buffer[total_len:]
            
            payload = Protocol.unpack_payload(payload_data, msg_type)
            self._handle_message(msg_type, payload)
    
    def _handle_message(self, msg_type: MessageType, payload):
        """处理接收到的消息"""
        if msg_type == MessageType.ACK:
            self._handle_ack(payload)
        elif msg_type == MessageType.ERROR:
            error = payload.get("error", "未知错误") if isinstance(payload, dict) else str(payload)
            self._handle_error(error)
        elif msg_type == MessageType.USER_LIST:
            self._handle_user_list(payload)
        elif msg_type == MessageType.USER_JOIN:
            self._handle_user_join(payload)
        elif msg_type == MessageType.USER_LEAVE:
            self._handle_user_leave(payload)
        elif msg_type in (MessageType.BROADCAST_MSG, MessageType.PRIVATE_MSG, MessageType.TEXT_MSG):
            self._handle_text_message(msg_type, payload)
        elif msg_type == MessageType.FILE_START:
            self._handle_file_start(payload)
        elif msg_type == MessageType.FILE_DATA:
            self._handle_file_data(payload)
        elif msg_type == MessageType.FILE_END:
            self._handle_file_end(payload)
    
    def _handle_ack(self, payload):
        """处理确认消息"""
        ack_type = payload.get("type", "") if isinstance(payload, dict) else ""
        
        if ack_type == "login":
            self.logged_in = True
    
    def _handle_user_list(self, payload):
        """处理用户列表"""
        if isinstance(payload, dict):
            self.online_users = payload.get("users", [])
        
        if self.on_user_list:
            self.on_user_list(self.online_users)
    
    def _handle_user_join(self, payload):
        """处理用户加入"""
        username = payload.get("username", "") if isinstance(payload, dict) else ""
        
        if username and username not in self.online_users:
            self.online_users.append(username)
        
        if self.on_user_join:
            self.on_user_join(username)
        
        # 也作为系统消息显示
        if self.on_message:
            message = Message(
                msg_type=MessageType.USER_JOIN,
                payload=payload,
                sender=username
            )
            self.on_message(message)
    
    def _handle_user_leave(self, payload):
        """处理用户离开"""
        username = payload.get("username", "") if isinstance(payload, dict) else ""
        
        if username in self.online_users:
            self.online_users.remove(username)
        
        if self.on_user_leave:
            self.on_user_leave(username)
        
        # 也作为系统消息显示
        if self.on_message:
            message = Message(
                msg_type=MessageType.USER_LEAVE,
                payload=payload,
                sender=username
            )
            self.on_message(message)
    
    def _handle_text_message(self, msg_type: MessageType, payload):
        """处理文本消息"""
        if self.on_message:
            message = Message.from_payload(msg_type, payload)
            self.on_message(message)
    
    def _handle_file_start(self, payload):
        """处理文件传输开始"""
        file_id = payload.get("file_id")
        filename = payload.get("filename")
        filesize = payload.get("filesize")
        checksum = payload.get("checksum")
        sender = payload.get("from")
        target = payload.get("to")
        
        # 准备接收文件
        info = self.file_handler.prepare_receive(
            file_id=file_id,
            filename=filename,
            filesize=filesize,
            checksum=checksum,
            sender=sender,
            target=target
        )
        
        if self.on_file_start:
            self.on_file_start(info)
        
        # 显示文件传输消息
        if self.on_message:
            message = Message(
                msg_type=MessageType.FILE_START,
                payload=payload,
                sender=sender
            )
            self.on_message(message)
    
    def _handle_file_data(self, payload):
        """处理文件数据块"""
        if isinstance(payload, dict):
            file_id = payload.get("file_id")
            chunk_index = payload.get("chunk_index")
            data_b64 = payload.get("data")
            
            if data_b64:
                data = base64.b64decode(data_b64)
                self.file_handler.receive_chunk(file_id, chunk_index, data)
    
    def _handle_file_end(self, payload):
        """处理文件传输结束"""
        file_id = payload.get("file_id")
        
        # 完成文件接收
        success = self.file_handler.finalize_receive(file_id)
        
        if success and self.on_message:
            info = self.file_handler.get_transfer_info(file_id)
            message = Message(
                msg_type=MessageType.FILE_END,
                payload=payload,
                sender=info.sender if info else ""
            )
            self.on_message(message)
    
    def _on_file_progress(self, info: FileTransferInfo):
        """文件传输进度回调"""
        if self.on_file_progress:
            self.on_file_progress(info)
    
    def _on_file_complete(self, info: FileTransferInfo):
        """文件传输完成回调"""
        if self.on_file_complete:
            self.on_file_complete(info)
    
    def _on_file_error(self, file_id: str, error: str):
        """文件传输错误回调"""
        self._handle_error(f"文件传输错误: {error}")
    
    def _handle_error(self, error: str):
        """处理错误"""
        if self.on_error:
            self.on_error(error)
        else:
            print(f"[Error] {error}")
