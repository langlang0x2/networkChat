"""
消息协议定义模块
定义消息帧格式和消息类型
"""

import struct
import json
from enum import IntEnum
from typing import Tuple, Optional, Any


class MessageType(IntEnum):
    """消息类型枚举"""
    # 文本消息
    TEXT_MSG = 0x01        # 普通文本消息
    BROADCAST_MSG = 0x02   # 广播消息
    
    # 文件传输
    FILE_START = 0x10      # 文件传输开始
    FILE_DATA = 0x11       # 文件数据块
    FILE_END = 0x12        # 文件传输结束
    FILE_ACCEPT = 0x13     # 接受文件传输
    FILE_REJECT = 0x14     # 拒绝文件传输
    
    # 用户管理
    USER_LOGIN = 0x20      # 用户登录
    USER_LOGOUT = 0x21     # 用户登出
    USER_LIST = 0x22       # 用户列表
    USER_JOIN = 0x23       # 用户加入通知
    USER_LEAVE = 0x24      # 用户离开通知
    
    # 系统消息
    HEARTBEAT = 0x30       # 心跳包
    ACK = 0x31             # 确认响应
    ERROR = 0x32           # 错误消息
    
    # 私聊消息
    PRIVATE_MSG = 0x40     # 私聊消息

    # 语音聊天（PCM 分块流式传输）
    VOICE_START = 0x50     # 语音开始
    VOICE_DATA = 0x51      # 语音数据块
    VOICE_END = 0x52       # 语音结束


class Protocol:
    """
    消息协议处理类
    
    消息帧格式:
    +----------+----------+----------+----------------+
    | Header   | Type     | Length   | Payload        |
    | 4 bytes  | 1 byte   | 4 bytes  | Variable       |
    | 0x43484154 | MsgType | PayloadLen | JSON/Binary  |
    +----------+----------+----------+----------------+
    
    Header: 魔数 "CHAT" (0x43484154)
    Type: 消息类型 (1字节)
    Length: 载荷长度 (4字节, 大端序)
    Payload: 消息内容 (JSON格式或二进制数据)
    """
    
    # 协议常量
    MAGIC_NUMBER = b'CHAT'  # 魔数
    HEADER_SIZE = 9         # 头部大小: 4(魔数) + 1(类型) + 4(长度)
    MAX_PAYLOAD_SIZE = 10 * 1024 * 1024  # 最大载荷: 10MB
    
    # 文件传输相关
    CHUNK_SIZE = 64 * 1024  # 文件分块大小: 64KB
    
    @staticmethod
    def pack_message(msg_type: MessageType, payload: Any) -> bytes:
        """
        打包消息
        
        Args:
            msg_type: 消息类型
            payload: 消息载荷 (dict/str/bytes)
        
        Returns:
            打包后的字节数据
        """
        # 处理载荷
        if isinstance(payload, dict):
            payload_bytes = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        elif isinstance(payload, str):
            payload_bytes = payload.encode('utf-8')
        elif isinstance(payload, bytes):
            payload_bytes = payload
        else:
            payload_bytes = str(payload).encode('utf-8')
        
        # 检查载荷大小
        if len(payload_bytes) > Protocol.MAX_PAYLOAD_SIZE:
            raise ValueError(f"Payload too large: {len(payload_bytes)} > {Protocol.MAX_PAYLOAD_SIZE}")
        
        # 构建消息帧
        header = Protocol.MAGIC_NUMBER
        msg_type_byte = struct.pack('B', msg_type)
        length = struct.pack('>I', len(payload_bytes))
        
        return header + msg_type_byte + length + payload_bytes
    
    @staticmethod
    def unpack_header(data: bytes) -> Tuple[Optional[MessageType], Optional[int]]:
        """
        解析消息头部
        
        Args:
            data: 至少9字节的头部数据
        
        Returns:
            (消息类型, 载荷长度) 或 (None, None) 如果解析失败
        """
        if len(data) < Protocol.HEADER_SIZE:
            return None, None
        
        # 验证魔数
        if data[:4] != Protocol.MAGIC_NUMBER:
            return None, None
        
        # 解析类型和长度
        msg_type = struct.unpack('B', data[4:5])[0]
        payload_len = struct.unpack('>I', data[5:9])[0]
        
        try:
            msg_type = MessageType(msg_type)
        except ValueError:
            return None, None
        
        return msg_type, payload_len
    
    @staticmethod
    def unpack_payload(data: bytes, msg_type: MessageType) -> Any:
        """
        解析消息载荷
        
        Args:
            data: 载荷字节数据
            msg_type: 消息类型
        
        Returns:
            解析后的载荷 (dict/bytes)
        """
        # 所有消息（包括 FILE_DATA）默认都按 JSON 解析。
        # 说明：本项目的 FILE_DATA 采用 base64 字符串封装在 JSON payload 中，
        # 因此不能在这里直接返回原始 bytes，否则上层会拿不到 file_id/chunk_index。
        try:
            return json.loads(data.decode('utf-8'))
        except (json.JSONDecodeError, UnicodeDecodeError):
            return data
    
    @staticmethod
    def create_text_message(sender: str, content: str, target: str = "all") -> bytes:
        """创建文本消息"""
        payload = {
            "from": sender,
            "to": target,
            "content": content
        }
        if target == "all":
            return Protocol.pack_message(MessageType.BROADCAST_MSG, payload)
        else:
            return Protocol.pack_message(MessageType.PRIVATE_MSG, payload)
    
    @staticmethod
    def create_login_message(username: str) -> bytes:
        """创建登录消息"""
        payload = {"username": username}
        return Protocol.pack_message(MessageType.USER_LOGIN, payload)
    
    @staticmethod
    def create_logout_message(username: str) -> bytes:
        """创建登出消息"""
        payload = {"username": username}
        return Protocol.pack_message(MessageType.USER_LOGOUT, payload)
    
    @staticmethod
    def create_user_list_message(users: list) -> bytes:
        """创建用户列表消息"""
        payload = {"users": users}
        return Protocol.pack_message(MessageType.USER_LIST, payload)
    
    @staticmethod
    def create_error_message(error: str) -> bytes:
        """创建错误消息"""
        payload = {"error": error}
        return Protocol.pack_message(MessageType.ERROR, payload)
    
    @staticmethod
    def create_file_start_message(sender: str, target: str, filename: str, 
                                   filesize: int, file_id: str, checksum: str) -> bytes:
        """创建文件传输开始消息"""
        payload = {
            "from": sender,
            "to": target,
            "filename": filename,
            "filesize": filesize,
            "file_id": file_id,
            "checksum": checksum
        }
        return Protocol.pack_message(MessageType.FILE_START, payload)
    
    @staticmethod
    def create_file_data_message(file_id: str, chunk_index: int, data: bytes) -> bytes:
        """创建文件数据块消息"""
        import base64
        payload = {
            "file_id": file_id,
            "chunk_index": chunk_index,
            "data": base64.b64encode(data).decode('ascii')
        }
        return Protocol.pack_message(MessageType.FILE_DATA, payload)
    
    @staticmethod
    def create_file_end_message(file_id: str, total_chunks: int) -> bytes:
        """创建文件传输结束消息"""
        payload = {
            "file_id": file_id,
            "total_chunks": total_chunks
        }
        return Protocol.pack_message(MessageType.FILE_END, payload)
