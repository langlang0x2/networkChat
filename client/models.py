"""
数据模型层 - 管理会话和消息状态
"""

import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional
from pathlib import Path


@dataclass
class MessageItem:
    """消息项"""
    kind: str  # 'text' | 'image' | 'audio' | 'file' | 'media' | 'system'
    text: str = ""
    sender: str = ""
    is_me: bool = False
    timestamp: float = field(default_factory=time.time)
    
    # 图片相关
    image_path: str = ""
    image_obj: object = None
    
    # 音频相关
    audio_path: str = ""
    audio_duration: float = 0.0

    # 通用文件/媒体相关
    file_path: str = ""
    file_name: str = ""
    file_size: int = 0


@dataclass
class Conversation:
    """会话"""
    key: str  # 会话唯一标识（"all" 或用户名）
    display_name: str  # 显示名称
    messages: List[MessageItem] = field(default_factory=list)
    unread_count: int = 0
    last_message_time: float = 0.0
    is_online: bool = True
    
    def add_message(self, msg: MessageItem):
        """添加消息"""
        self.messages.append(msg)
        self.last_message_time = msg.timestamp
        if not msg.is_me:
            self.unread_count += 1
    
    def mark_as_read(self):
        """标记为已读"""
        self.unread_count = 0
    
    def get_last_message_preview(self) -> str:
        """获取最后一条消息预览"""
        if not self.messages:
            return ""
        
        last = self.messages[-1]
        if last.kind == "text":
            return last.text[:30]
        elif last.kind == "image":
            return "[图片]"
        elif last.kind == "audio":
            return "[语音]"
        elif last.kind == "file":
            return "[文件]"
        elif last.kind == "media":
            return "[媒体]"
        elif last.kind == "system":
            return last.text[:30]
        return ""
    
    def get_last_message_time_str(self) -> str:
        """获取最后消息时间字符串"""
        if not self.last_message_time:
            return ""
        
        now = time.time()
        diff = now - self.last_message_time
        
        if diff < 60:
            return "刚刚"
        elif diff < 3600:
            return f"{int(diff / 60)}分钟前"
        elif diff < 86400:
            return time.strftime("%H:%M", time.localtime(self.last_message_time))
        elif diff < 172800:
            return "昨天"
        else:
            return time.strftime("%m/%d", time.localtime(self.last_message_time))


class ChatModel:
    """聊天数据模型"""
    
    def __init__(self):
        self._conversations: Dict[str, Conversation] = {}
        self._active_key: Optional[str] = None
        self._online_users: List[str] = []
        self._my_username: str = ""
        
        # 初始化广播会话
        self._conversations["all"] = Conversation(
            key="all",
            display_name="广播",
            is_online=True
        )
        self._active_key = "all"
    
    def set_my_username(self, username: str):
        """设置当前用户名"""
        self._my_username = username
    
    def get_my_username(self) -> str:
        """获取当前用户名"""
        return self._my_username
    
    def update_online_users(self, users: List[str]):
        """更新在线用户列表"""
        self._online_users = [u for u in users if u and u != self._my_username]
        
        # 更新会话的在线状态
        for key, conv in self._conversations.items():
            if key != "all":
                conv.is_online = key in self._online_users
        
        # 为新上线的用户创建会话（如果还没有）
        for user in self._online_users:
            if user not in self._conversations:
                self._conversations[user] = Conversation(
                    key=user,
                    display_name=user,
                    is_online=True
                )
    
    def get_online_users(self) -> List[str]:
        """获取在线用户列表"""
        return self._online_users.copy()
    
    def add_message(self, conv_key: str, msg: MessageItem):
        """添加消息到指定会话"""
        if conv_key not in self._conversations:
            # 创建新会话
            self._conversations[conv_key] = Conversation(
                key=conv_key,
                display_name=conv_key if conv_key != "all" else "广播",
                is_online=conv_key in self._online_users or conv_key == "all"
            )
        
        self._conversations[conv_key].add_message(msg)
    
    def get_conversation(self, key: str) -> Optional[Conversation]:
        """获取指定会话"""
        return self._conversations.get(key)
    
    def get_all_conversations(self) -> List[Conversation]:
        """获取会话列表（左侧显示：广播 + 可私聊的在线用户）"""
        convs = list(self._conversations.values())

        # 广播会话始终在最前
        all_conv = [c for c in convs if c.key == "all"]
        other_convs = [c for c in convs if c.key != "all" and c.is_online]

        # 在线会话排序：有消息按时间倒序；无消息按名字
        has_msg = [c for c in other_convs if c.last_message_time > 0]
        no_msg = [c for c in other_convs if c.last_message_time == 0]

        has_msg.sort(key=lambda c: c.last_message_time, reverse=True)
        no_msg.sort(key=lambda c: c.display_name)

        return all_conv + has_msg + no_msg
    
    def set_active_conversation(self, key: str):
        """设置当前活动会话"""
        if key in self._conversations:
            self._active_key = key
            self._conversations[key].mark_as_read()
    
    def get_active_conversation(self) -> Optional[Conversation]:
        """获取当前活动会话"""
        if self._active_key:
            return self._conversations.get(self._active_key)
        return None
    
    def get_active_key(self) -> str:
        """获取当前活动会话key"""
        return self._active_key or "all"
    
    def clear_all(self):
        """清空所有会话"""
        self._conversations.clear()
        self._conversations["all"] = Conversation(
            key="all",
            display_name="广播",
            is_online=True
        )
        self._active_key = "all"
        self._online_users.clear()
