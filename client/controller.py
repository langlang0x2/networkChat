"""
控制器层 - 处理业务逻辑和事件
"""

import os
import sys
import time
import tempfile
import mimetypes
import wave
import threading
import queue
from pathlib import Path
from typing import Optional, Callable

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from client.client import ChatClient
from client.models import ChatModel, MessageItem, Conversation
from common.message import Message
from common.protocol import MessageType


class ChatController:
    """聊天控制器"""
    
    def __init__(self, model: ChatModel):
        self.model = model
        self.client = ChatClient()
        
        # 语音录制相关
        self._voice_recording = False
        self._voice_chunks = []
        self._voice_stream = None
        self._voice_start_ts = 0.0
        self._voice_frames = 0
        self._voice_sr = 16000
        self._voice_ch = 1
        
        
        # UI回调（由GUI层设置）
        self.on_ui_update: Optional[Callable] = None
        self.on_status_change: Optional[Callable[[str], None]] = None
        self.on_file_status: Optional[Callable[[str], None]] = None
        self.on_error: Optional[Callable[[str], None]] = None
        self.on_choose_file: Optional[Callable[[], Optional[str]]] = None
        
        # 设置客户端回调
        self._setup_client_callbacks()
    
    def _setup_client_callbacks(self):
        """设置客户端回调"""
        self.client.on_message = self._handle_message
        self.client.on_user_list = self._handle_user_list
        self.client.on_user_join = self._handle_user_join
        self.client.on_user_leave = self._handle_user_leave
        self.client.on_error = self._handle_error
        self.client.on_disconnect = self._handle_disconnect
        self.client.on_file_progress = self._handle_file_progress
        self.client.on_file_complete = self._handle_file_complete

    def _handle_user_join(self, username: str):
        """处理用户加入（用于刷新左侧会话列表）"""
        # ChatClient 会维护 online_users，这里以其为准同步到模型
        self.model.update_online_users(getattr(self.client, "online_users", []))
        if self.on_ui_update:
            self.on_ui_update()

    def _handle_user_leave(self, username: str):
        """处理用户离开（用于刷新左侧会话列表）"""
        self.model.update_online_users(getattr(self.client, "online_users", []))
        if self.on_ui_update:
            self.on_ui_update()
    
    def connect(self, host: str, port: int, username: str) -> bool:
        """连接到服务器"""
        self.model.set_my_username(username)
        success = self.client.connect(host, port, username)
        
        if success:
            if self.on_status_change:
                self.on_status_change("已连接")
            # 请求用户列表
            self.client.request_user_list()
        else:
            if self.on_status_change:
                self.on_status_change("连接失败")
        
        return success
    
    def disconnect(self):
        """断开连接"""
        self.client.disconnect()
        self.model.clear_all()
        if self.on_status_change:
            self.on_status_change("已断开")
    
    def send_message(self, content: str, target: Optional[str] = None) -> bool:
        """发送消息"""
        if not self.client.connected or not self.client.logged_in:
            return False
        
        if target is None:
            target = self.model.get_active_key()
        
        success = self.client.send_message(content, target=target)
        
        if success:
            # 注意：服务器会回显消息，所以不在这里添加到模型
            pass
        
        return success
    
    def send_file(
        self,
        file_path: Optional[str] = None,
        target: Optional[str] = None,
        *,
        add_to_model: bool = True,
    ) -> bool:
        """发送文件"""
        if not self.client.connected or not self.client.logged_in:
            return False
        
        if file_path is None:
            if self.on_choose_file:
                file_path = self.on_choose_file()
            else:
                file_path = None
            if not file_path:
                return False
        
        if target is None:
            target = self.model.get_active_key()
        
        success = self.client.send_file(file_path, target=target)
        
        if success and self.on_file_status:
            self.on_file_status(f"开始发送: {Path(file_path).name}")

        # 服务器不会把文件回显给发送者，因此这里需要在本地会话中立刻插入一条“我发送了文件”的消息。
        if success and add_to_model:
            try:
                path = Path(file_path)
                suffix = path.suffix.lower()
                conv_key = "all" if target == "all" else target
                me = self.model.get_my_username()

                if suffix in {".png", ".gif", ".jpg", ".jpeg", ".bmp", ".webp"}:
                    msg = MessageItem(
                        kind="image",
                        sender=me,
                        is_me=True,
                        timestamp=time.time(),
                        image_path=str(path),
                    )
                elif suffix in {".wav", ".mp3", ".aac", ".flac", ".m4a", ".ogg", ".wma", ".mp4", ".avi", ".mkv", ".mov", ".webm"}:
                    # 这里的“media”用于音/视频文件（非按住说话的短语音消息）。
                    msg = MessageItem(
                        kind="media",
                        sender=me,
                        is_me=True,
                        timestamp=time.time(),
                        file_path=str(path),
                        file_name=path.name,
                        file_size=path.stat().st_size if path.exists() else 0,
                    )
                else:
                    msg = MessageItem(
                        kind="file",
                        sender=me,
                        is_me=True,
                        timestamp=time.time(),
                        file_path=str(path),
                        file_name=path.name,
                        file_size=path.stat().st_size if path.exists() else 0,
                    )

                self.model.add_message(conv_key, msg)
                if self.on_ui_update:
                    self.on_ui_update()
            except Exception:
                # 不影响文件实际发送
                pass
        
        return success
    
    def start_voice_recording(self):
        """开始录音"""
        if not self.client.connected or not self.client.logged_in:
            return False
        
        if self._voice_recording:
            return False
        
        try:
            import sounddevice as sd
        except ImportError:
            if self.on_error:
                self.on_error("未安装 sounddevice\n请执行: pip install sounddevice")
            return False
        
        self._voice_chunks.clear()
        self._voice_recording = True
        self._voice_start_ts = 0.0
        self._voice_frames = 0
        
        if self.on_file_status:
            self.on_file_status("录音中... 松开发送")
        
        def callback(indata, frames, time_info, status):
            if self._voice_recording:
                try:
                    self._voice_chunks.append(bytes(indata))
                    self._voice_frames += int(frames or 0)
                except Exception:
                    pass
        
        try:
            self._voice_stream = sd.RawInputStream(
                samplerate=self._voice_sr,
                channels=self._voice_ch,
                dtype="int16",
                callback=callback
            )
            self._voice_stream.start()
            # 以“真正开始采样”的时间作为起点，避免设备启动延迟导致时长虚高
            self._voice_start_ts = time.time()
            return True
        except Exception as e:
            self._voice_recording = False
            if self.on_file_status:
                self.on_file_status("")
            if self.on_error:
                self.on_error(f"无法打开麦克风: {e}")
            return False
    
    def stop_voice_recording(self, send: bool = True):
        """停止录音"""
        if not self._voice_recording:
            return
        
        self._voice_recording = False
        
        try:
            if self._voice_stream:
                self._voice_stream.stop()
                self._voice_stream.close()
        except Exception:
            pass
        finally:
            self._voice_stream = None
            if self.on_file_status:
                self.on_file_status("")
        
        # 用采样帧数计算真实录音时长，比墙钟时间更准确
        duration = 0.0
        try:
            if self._voice_sr > 0 and self._voice_frames > 0:
                duration = float(self._voice_frames) / float(self._voice_sr)
        except Exception:
            duration = 0.0

        if duration <= 0 and self._voice_start_ts:
            duration = max(0.0, time.time() - self._voice_start_ts)
        
        if not send or duration < 0.3 or not self._voice_chunks:
            self._voice_chunks.clear()
            return
        
        # 保存为WAV文件
        try:
            voice_path = self._save_voice_wav(self._voice_chunks)
            target = self.model.get_active_key()
            
            # 发送文件
            success = self.send_file(str(voice_path), target, add_to_model=False)
            
            if success:
                # 在本地会话添加语音消息
                msg = MessageItem(
                    kind="audio",
                    sender=self.model.get_my_username(),
                    is_me=True,
                    audio_path=str(voice_path),
                    audio_duration=duration
                )
                conv_key = "all" if target == "all" else target
                self.model.add_message(conv_key, msg)
                
                if self.on_ui_update:
                    self.on_ui_update()
        
        except Exception as e:
            if self.on_error:
                self.on_error(f"语音发送失败: {e}")
        finally:
            self._voice_chunks.clear()
    
    def _save_voice_wav(self, chunks) -> Path:
        """保存语音为WAV文件"""
        out_dir = Path(tempfile.gettempdir()) / "NetworkChat" / "voice"
        out_dir.mkdir(parents=True, exist_ok=True)
        name = time.strftime("voice_%Y%m%d_%H%M%S.wav")
        out_path = out_dir / name
        
        with wave.open(str(out_path), "wb") as wf:
            wf.setnchannels(self._voice_ch)
            wf.setsampwidth(2)
            wf.setframerate(self._voice_sr)
            for chunk in chunks:
                wf.writeframes(chunk)
        
        return out_path
    
    def request_user_list(self):
        """请求用户列表"""
        if self.client.connected:
            self.client.request_user_list()
    
    def switch_conversation(self, key: str):
        """切换会话"""
        self.model.set_active_conversation(key)
        if self.on_ui_update:
            self.on_ui_update()
    
    def _handle_message(self, msg: Message):
        """处理收到的消息"""
        # 跳过文件传输相关的展示：
        # - FILE_START/FILE_END 在 ChatClient 会通过 on_message 回调出来，但本 GUI 以 on_file_complete 的结果为准
        #   （否则私聊文件/图片会被默认路由到广播会话，造成“出现在广播里”的错觉）。
        if msg.msg_type in (MessageType.FILE_START, MessageType.FILE_END):
            return
        
        # 确定消息归属的会话
        conv_key = self._get_conversation_key_for_message(msg)
        
        # 判断是否是自己发的
        is_me = (msg.sender == self.model.get_my_username())
        
        # 创建消息项
        if msg.msg_type in (MessageType.USER_JOIN, MessageType.USER_LEAVE, MessageType.ERROR):
            # 系统消息
            message_item = MessageItem(
                kind="system",
                text=msg.to_display_string(),
                timestamp=msg.timestamp
            )
        elif msg.msg_type in (MessageType.BROADCAST_MSG, MessageType.PRIVATE_MSG, MessageType.TEXT_MSG):
            # 文本消息：存原始内容，显示由前端决定
            message_item = MessageItem(
                kind="text",
                text=msg.content,
                sender=msg.sender,
                is_me=is_me,
                timestamp=msg.timestamp
            )
        else:
            # 其它类型（如 FILE_START 等）：保留原有可读展示
            message_item = MessageItem(
                kind="system" if msg.msg_type in (MessageType.FILE_START,) else "text",
                text=msg.to_display_string(),
                sender=msg.sender,
                is_me=is_me,
                timestamp=msg.timestamp
            )
        
        self.model.add_message(conv_key, message_item)
        
        if self.on_ui_update:
            self.on_ui_update()
    
    def _handle_user_list(self, users):
        """处理用户列表"""
        self.model.update_online_users(users)
        if self.on_ui_update:
            self.on_ui_update()
    
    def _handle_error(self, error):
        """处理错误"""
        if self.on_error:
            self.on_error(str(error))
        else:
            # 保底：避免 GUI 框架耦合时直接崩溃
            print(f"[Error] {error}")
    
    def _handle_disconnect(self):
        """处理断开连接"""
        if self.on_status_change:
            self.on_status_change("已断开")
        if self.on_ui_update:
            self.on_ui_update()
    
    def _handle_file_progress(self, info):
        """处理文件传输进度"""
        if self.on_file_status:
            try:
                self.on_file_status(f"文件传输: {info.filename} - {info.progress_percent}%")
            except Exception:
                self.on_file_status("文件传输中...")
    
    def _handle_file_complete(self, info):
        """处理文件传输完成"""
        if self.on_file_status:
            self.on_file_status("文件接收完成")
        
        try:
            file_path = Path(str(info.file_path))
            filename = getattr(info, "filename", file_path.name)
            sender = getattr(info, "sender", "")
            target = getattr(info, "target", "all")
        except Exception:
            return
        
        # 确定会话
        me = self.model.get_my_username()
        is_me = (sender == me)
        
        if target == "all":
            # 广播文件
            conv_key = "all"
        elif is_me:
            # 自己发的文件，会话key是接收者
            conv_key = target
        else:
            # 别人发的文件，会话key是发送者
            conv_key = sender
        
        # 判断文件类型
        suffix = file_path.suffix.lower()
        lower_name = (filename or file_path.name or "").lower()
        
        # 语音聊天（Push-to-Talk）：本项目按住录音生成 voice_*.wav
        if suffix == ".wav" and lower_name.startswith("voice_"):
            duration = self._get_audio_duration(file_path)
            msg = MessageItem(
                kind="audio",
                sender=sender,
                is_me=is_me,
                audio_path=str(file_path),
                audio_duration=duration,
            )
            self.model.add_message(conv_key, msg)
        
        elif suffix in {".png", ".gif", ".jpg", ".jpeg", ".bmp", ".webp"}:
            # 图片消息（由前端框架负责加载/预览）
            msg = MessageItem(
                kind="image",
                sender=sender,
                is_me=is_me,
                image_path=str(file_path)
            )
            self.model.add_message(conv_key, msg)

        elif suffix in {".wav", ".mp3", ".aac", ".flac", ".m4a", ".ogg", ".wma", ".mp4", ".avi", ".mkv", ".mov", ".webm"}:
            # 普通音/视频文件：统一展示为 media（点击用系统默认程序播放）
            msg = MessageItem(
                kind="media",
                sender=sender,
                is_me=is_me,
                file_path=str(file_path),
                file_name=filename,
                file_size=getattr(info, "filesize", 0) or 0,
            )
            self.model.add_message(conv_key, msg)
        
        else:
            # 其他文件：按“文件”展示，提供下载/另存为
            msg = MessageItem(
                kind="file",
                sender=sender,
                is_me=is_me,
                file_path=str(file_path),
                file_name=filename,
                file_size=getattr(info, "filesize", 0) or 0,
            )
            self.model.add_message(conv_key, msg)
        
        if self.on_ui_update:
            self.on_ui_update()
    
    def _get_conversation_key_for_message(self, msg: Message) -> str:
        """获取消息对应的会话key"""
        me = self.model.get_my_username()
        
        # 广播消息：统一放在"all"会话
        if msg.msg_type == MessageType.BROADCAST_MSG:
            return "all"
        
        # 私聊消息：根据发送者和接收者确定会话
        if msg.msg_type == MessageType.PRIVATE_MSG:
            if msg.sender == me:
                # 自己发的私聊，会话key是接收者
                return msg.target if msg.target != "all" else "all"
            else:
                # 别人发给自己的私聊，会话key是发送者
                return msg.sender
        
        # TEXT_MSG：根据target判断
        if msg.msg_type == MessageType.TEXT_MSG:
            if msg.target == "all":
                return "all"
            elif msg.sender == me:
                # 自己发的，会话key是接收者
                return msg.target
            else:
                # 别人发的，会话key是发送者
                return msg.sender
        
        # 系统消息、用户加入/离开等：放在"all"会话
        return "all"
    
    def _get_audio_duration(self, file_path: Path) -> float:
        """获取音频时长"""
        try:
            with wave.open(str(file_path), "rb") as wf:
                frames = wf.getnframes()
                rate = wf.getframerate()
                return frames / float(rate)
        except Exception:
            return 0.0
    
    def play_audio(self, audio_path: str):
        """播放音频（系统默认播放器）"""
        self.open_file(audio_path, missing_msg="音频文件不存在", fail_prefix="无法播放音频")

    def open_file(self, file_path: str, *, missing_msg: str = "文件不存在", fail_prefix: str = "无法打开文件"):
        """使用系统默认程序打开文件（用于媒体播放/打开接收的文件）。"""
        path = Path(file_path)
        if not path.exists():
            if self.on_error:
                self.on_error(missing_msg)
            return

        try:
            if os.name == "nt":
                os.startfile(str(path))
            elif sys.platform == "darwin":
                import subprocess

                subprocess.Popen(["open", str(path)])
            else:
                import subprocess

                subprocess.Popen(["xdg-open", str(path)])
        except Exception as e:
            if self.on_error:
                self.on_error(f"{fail_prefix}: {e}")
