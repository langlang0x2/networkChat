"""
消息类定义模块
"""

import time
from dataclasses import dataclass, field
from typing import Optional, Any
from .protocol import MessageType


@dataclass
class Message:
    """消息数据类"""
    msg_type: MessageType
    payload: Any
    sender: str = ""
    target: str = "all"
    timestamp: float = field(default_factory=time.time)
    
    @property
    def content(self) -> str:
        """获取消息内容"""
        if isinstance(self.payload, dict):
            return self.payload.get("content", "")
        return str(self.payload)
    
    @property
    def is_broadcast(self) -> bool:
        """是否为广播消息"""
        return self.target == "all"
    
    @property
    def is_file_transfer(self) -> bool:
        """是否为文件传输消息"""
        return self.msg_type in (
            MessageType.FILE_START,
            MessageType.FILE_DATA,
            MessageType.FILE_END
        )
    
    def to_display_string(self) -> str:
        """转换为显示字符串"""
        time_str = time.strftime("%H:%M:%S", time.localtime(self.timestamp))
        
        if self.msg_type == MessageType.BROADCAST_MSG:
            return f"[{time_str}] {self.sender}: {self.content}"
        elif self.msg_type == MessageType.PRIVATE_MSG:
            return f"[{time_str}] {self.sender} (私聊): {self.content}"
        elif self.msg_type == MessageType.USER_JOIN:
            return f"[{time_str}] >>> {self.sender} 加入了聊天室"
        elif self.msg_type == MessageType.USER_LEAVE:
            return f"[{time_str}] <<< {self.sender} 离开了聊天室"
        elif self.msg_type == MessageType.FILE_START:
            if isinstance(self.payload, dict):
                filename = self.payload.get("filename", "未知文件")
                filesize = self.payload.get("filesize", 0)
                size_str = format_file_size(filesize)
                return f"[{time_str}] {self.sender} 正在发送文件: {filename} ({size_str})"
        elif self.msg_type == MessageType.FILE_END:
            return f"[{time_str}] 文件传输完成"
        elif self.msg_type == MessageType.ERROR:
            if isinstance(self.payload, dict):
                return f"[{time_str}] 错误: {self.payload.get('error', '未知错误')}"
        
        return f"[{time_str}] {self.payload}"
    
    @classmethod
    def from_payload(cls, msg_type: MessageType, payload: Any) -> 'Message':
        """从载荷创建消息对象"""
        sender = ""
        target = "all"
        
        if isinstance(payload, dict):
            sender = payload.get("from", payload.get("username", ""))
            target = payload.get("to", "all")
        
        return cls(
            msg_type=msg_type,
            payload=payload,
            sender=sender,
            target=target
        )


def format_file_size(size: int) -> str:
    """格式化文件大小"""
    units = ['B', 'KB', 'MB', 'GB', 'TB']
    unit_index = 0
    size_float = float(size)
    
    while size_float >= 1024 and unit_index < len(units) - 1:
        size_float /= 1024
        unit_index += 1
    
    if unit_index == 0:
        return f"{int(size_float)} {units[unit_index]}"
    return f"{size_float:.2f} {units[unit_index]}"
