#!/usr/bin/env python3
"""PySide6 (Qt) GUI client.

目标：替换 Tkinter 前端，但复用现有 MVC（ChatModel/ChatController）。
UI：顶部连接栏 + 左侧会话列表（名称+最后消息预览）+ 右侧消息历史与输入发送。
"""

from __future__ import annotations

from dataclasses import dataclass
import time
import os
import shutil
import re
from typing import Optional

from PySide6 import QtCore, QtWidgets, QtGui

from client.models import ChatModel
from client.controller import ChatController


@dataclass
class _ConvRow:
    key: str
    title: str
    preview: str
    unread: int


class _Bridge(QtCore.QObject):
    ui_update = QtCore.Signal()
    status_change = QtCore.Signal(str)
    file_status = QtCore.Signal(str)
    error = QtCore.Signal(str)


class _FnRunnable(QtCore.QRunnable):
    """Run a Python callable in Qt's global thread pool."""

    def __init__(self, fn):
        super().__init__()
        self._fn = fn

    def run(self):  # noqa: N802 (Qt API)
        self._fn()


class _BubbleFactory:
    MAX_IMAGE_W = 360
    MAX_IMAGE_H = 260
    MAX_TEXT_W = 560
    MIN_BUBBLE_W = 0
    BG_ME = "#DCF8C6"   # 我方气泡
    BG_PEER = "#F1F0F0"  # 对方气泡
    TEXT_COLOR = "#222222"

    _LONG_TOKEN_RE = re.compile(r"([A-Za-z0-9_./\\\\\-:=?&%+~#@]{40,})")

    @staticmethod
    def _wrap_long_tokens(text: str) -> str:
        """给超长连续 token 插入零宽断点，避免 QLabel 无法换行而被裁切。"""

        def _insert_breaks(token: str, step: int = 24) -> str:
            if len(token) <= step:
                return token
            return "\u200b".join(token[i : i + step] for i in range(0, len(token), step))

        return _BubbleFactory._LONG_TOKEN_RE.sub(lambda m: _insert_breaks(m.group(1)), text)

    @staticmethod
    def _format_bytes(n: int) -> str:
        try:
            n = int(n)
        except Exception:
            return ""
        if n < 1024:
            return f"{n}B"
        if n < 1024 * 1024:
            return f"{n / 1024:.1f}KB"
        if n < 1024 * 1024 * 1024:
            return f"{n / (1024 * 1024):.1f}MB"
        return f"{n / (1024 * 1024 * 1024):.1f}GB"

    @staticmethod
    def _bubble_frame(bg: str) -> QtWidgets.QFrame:
        frame = QtWidgets.QFrame()
        frame.setStyleSheet(
            "QFrame {"
            f"background: {bg};"
            "border-radius: 8px;"
            "padding: 8px;"
            "}"
        )
        # 气泡按内容收缩：不强制最小宽度，并尽量不扩展占满整行
        if _BubbleFactory.MIN_BUBBLE_W:
            frame.setMinimumWidth(_BubbleFactory.MIN_BUBBLE_W)
        frame.setSizePolicy(QtWidgets.QSizePolicy.Policy.Maximum, QtWidgets.QSizePolicy.Policy.Preferred)
        return frame

    @staticmethod
    def system(text: str) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        lay = QtWidgets.QHBoxLayout(w)
        lay.setContentsMargins(0, 4, 0, 4)
        lay.addStretch(1)
        label = QtWidgets.QLabel(text)
        label.setWordWrap(True)
        label.setStyleSheet("QLabel { color: #666; font-size: 12px; }")
        lay.addWidget(label)
        lay.addStretch(1)
        return w

    @staticmethod
    def time_line(text: str, *, is_me: bool) -> QtWidgets.QWidget:
        """弱信息时间行：位于气泡上方，不带背景。"""
        w = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(w)
        row.setContentsMargins(0, 2, 0, 0)
        if is_me:
            row.addStretch(1)
        label = QtWidgets.QLabel(text)
        label.setStyleSheet("QLabel { color: #888888; font-size: 11px; }")
        row.addWidget(label)
        if not is_me:
            row.addStretch(1)
        return w

    @staticmethod
    def text(text: str, is_me: bool, sender: str = "", *, show_sender: bool = True) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(w)
        row.setContentsMargins(0, 2, 0, 2)
        if is_me:
            row.addStretch(1)

        col = QtWidgets.QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(2)

        if show_sender and (not is_me) and sender:
            name = QtWidgets.QLabel(sender)
            name.setStyleSheet("QLabel { color: #888; font-size: 11px; }")
            col.addWidget(name)

        frame = _BubbleFactory._bubble_frame(_BubbleFactory.BG_ME if is_me else _BubbleFactory.BG_PEER)
        inner = QtWidgets.QVBoxLayout(frame)
        inner.setContentsMargins(8, 6, 8, 6)
        label = QtWidgets.QLabel(_BubbleFactory._wrap_long_tokens(text))
        label.setWordWrap(True)
        label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        label.setMaximumWidth(_BubbleFactory.MAX_TEXT_W)
        label.setStyleSheet(f"QLabel {{ color: {_BubbleFactory.TEXT_COLOR}; }}")
        label.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Preferred)
        inner.addWidget(label)
        col.addWidget(frame)

        row.addLayout(col)
        if not is_me:
            row.addStretch(1)
        return w

    @staticmethod
    def image(path: str, is_me: bool, sender: str = "", *, show_sender: bool = True) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(w)
        row.setContentsMargins(0, 2, 0, 2)
        if is_me:
            row.addStretch(1)

        col = QtWidgets.QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(2)
        if show_sender and (not is_me) and sender:
            name = QtWidgets.QLabel(sender)
            name.setStyleSheet("QLabel { color: #888; font-size: 11px; }")
            col.addWidget(name)

        frame = _BubbleFactory._bubble_frame(_BubbleFactory.BG_ME if is_me else _BubbleFactory.BG_PEER)
        inner = QtWidgets.QVBoxLayout(frame)
        inner.setContentsMargins(8, 6, 8, 6)

        pix = QtGui.QPixmap(path)
        label = QtWidgets.QLabel()
        if not pix.isNull():
            pix = pix.scaled(
                _BubbleFactory.MAX_IMAGE_W,
                _BubbleFactory.MAX_IMAGE_H,
                QtCore.Qt.AspectRatioMode.KeepAspectRatio,
                QtCore.Qt.TransformationMode.SmoothTransformation,
            )
            label.setPixmap(pix)
        else:
            label.setText("[图片]")
            label.setStyleSheet(f"QLabel {{ color: {_BubbleFactory.TEXT_COLOR}; }}")
        inner.addWidget(label)
        col.addWidget(frame)

        row.addLayout(col)
        if not is_me:
            row.addStretch(1)
        return w

    @staticmethod
    def audio(duration: float, on_play, is_me: bool, sender: str = "", *, show_sender: bool = True) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(w)
        row.setContentsMargins(0, 2, 0, 2)
        if is_me:
            row.addStretch(1)

        col = QtWidgets.QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(2)
        if show_sender and (not is_me) and sender:
            name = QtWidgets.QLabel(sender)
            name.setStyleSheet("QLabel { color: #888; font-size: 11px; }")
            col.addWidget(name)

        frame = _BubbleFactory._bubble_frame(_BubbleFactory.BG_ME if is_me else _BubbleFactory.BG_PEER)
        inner = QtWidgets.QHBoxLayout(frame)
        inner.setContentsMargins(8, 6, 8, 6)
        btn = QtWidgets.QPushButton(f"播放 ({duration:.1f}s)" if duration else "播放")
        btn.clicked.connect(on_play)
        inner.addWidget(btn)
        col.addWidget(frame)

        row.addLayout(col)
        if not is_me:
            row.addStretch(1)
        return w

    @staticmethod
    def file(filename: str, size: int, on_download, is_me: bool, sender: str = "", *, show_sender: bool = True) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(w)
        row.setContentsMargins(0, 2, 0, 2)
        if is_me:
            row.addStretch(1)

        col = QtWidgets.QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(2)
        if show_sender and (not is_me) and sender:
            name = QtWidgets.QLabel(sender)
            name.setStyleSheet("QLabel { color: #888; font-size: 11px; }")
            col.addWidget(name)

        frame = _BubbleFactory._bubble_frame(_BubbleFactory.BG_ME if is_me else _BubbleFactory.BG_PEER)
        inner = QtWidgets.QVBoxLayout(frame)
        inner.setContentsMargins(8, 6, 8, 6)

        size_str = _BubbleFactory._format_bytes(size) if size else ""
        title = f"文件：{filename}" + (f" ({size_str})" if size_str else "")
        label = QtWidgets.QLabel(title)
        label.setWordWrap(True)
        label.setMaximumWidth(_BubbleFactory.MAX_TEXT_W)
        label.setStyleSheet(f"QLabel {{ color: {_BubbleFactory.TEXT_COLOR}; }}")
        inner.addWidget(label)

        btn_row = QtWidgets.QHBoxLayout()
        btn_row.addStretch(1)
        btn = QtWidgets.QPushButton("Download")
        btn.clicked.connect(on_download)
        btn_row.addWidget(btn)
        inner.addLayout(btn_row)

        col.addWidget(frame)
        row.addLayout(col)
        if not is_me:
            row.addStretch(1)
        return w

    @staticmethod
    def media(filename: str, on_play, is_me: bool, sender: str = "", *, show_sender: bool = True) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(w)
        row.setContentsMargins(0, 2, 0, 2)
        if is_me:
            row.addStretch(1)

        col = QtWidgets.QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(2)
        if show_sender and (not is_me) and sender:
            name = QtWidgets.QLabel(sender)
            name.setStyleSheet("QLabel { color: #888; font-size: 11px; }")
            col.addWidget(name)

        frame = _BubbleFactory._bubble_frame(_BubbleFactory.BG_ME if is_me else _BubbleFactory.BG_PEER)
        inner = QtWidgets.QHBoxLayout(frame)
        inner.setContentsMargins(8, 6, 8, 6)

        label = QtWidgets.QLabel(f"音/视频：{filename}")
        label.setWordWrap(True)
        label.setMaximumWidth(_BubbleFactory.MAX_TEXT_W)
        label.setStyleSheet(f"QLabel {{ color: {_BubbleFactory.TEXT_COLOR}; }}")
        inner.addWidget(label, 1)

        btn = QtWidgets.QPushButton("Play")
        btn.clicked.connect(on_play)
        inner.addWidget(btn)

        col.addWidget(frame)
        row.addLayout(col)
        if not is_me:
            row.addStretch(1)
        return w


class ModernChatQt(QtWidgets.QMainWindow):
    def __init__(self, default_host: str = "127.0.0.1", default_port: int = 9999, default_username: str = ""):
        super().__init__()

        self.setWindowTitle("NetworkChat - PySide6")
        self.resize(1100, 700)

        self.model = ChatModel()
        self.controller = ChatController(self.model)

        self._bridge = _Bridge()
        self._bridge.ui_update.connect(self._refresh_ui)
        self._bridge.status_change.connect(self._set_status)
        self._bridge.file_status.connect(self._set_file_status)
        self._bridge.error.connect(self._show_error)

        self.controller.on_ui_update = lambda: self._bridge.ui_update.emit()
        self.controller.on_status_change = lambda s: self._bridge.status_change.emit(s)
        self.controller.on_file_status = lambda s: self._bridge.file_status.emit(s)
        self.controller.on_error = lambda s: self._bridge.error.emit(s)
        self.controller.on_choose_file = self._choose_file

        self._connecting = False

        self._build_ui(default_host, default_port, default_username)
        self._set_connected(False)

    def eventFilter(self, obj, event):  # noqa: N802 (Qt API)
        if obj is getattr(self, "input_edit", None) and event.type() == QtCore.QEvent.Type.KeyPress:
            key = event.key()
            if key in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter):
                # Shift+Enter: 换行；Enter: 发送
                if event.modifiers() & QtCore.Qt.KeyboardModifier.ShiftModifier:
                    return False
                self._on_send_clicked()
                return True
        return super().eventFilter(obj, event)

    # ===== UI build =====

    def _build_ui(self, host: str, port: int, username: str):
        central = QtWidgets.QWidget(self)
        self.setCentralWidget(central)

        root = QtWidgets.QVBoxLayout(central)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        # Top connection bar
        bar = QtWidgets.QHBoxLayout()
        root.addLayout(bar)

        bar.addWidget(QtWidgets.QLabel("服务器:"))
        self.host_edit = QtWidgets.QLineEdit(host)
        self.host_edit.setFixedWidth(160)
        bar.addWidget(self.host_edit)

        bar.addWidget(QtWidgets.QLabel("端口:"))
        self.port_edit = QtWidgets.QLineEdit(str(port))
        self.port_edit.setFixedWidth(90)
        bar.addWidget(self.port_edit)

        bar.addWidget(QtWidgets.QLabel("用户名:"))
        self.user_edit = QtWidgets.QLineEdit(username)
        self.user_edit.setFixedWidth(140)
        bar.addWidget(self.user_edit)

        self.connect_btn = QtWidgets.QPushButton("连接")
        self.connect_btn.clicked.connect(self._on_connect_clicked)
        bar.addWidget(self.connect_btn)

        self.disconnect_btn = QtWidgets.QPushButton("断开")
        self.disconnect_btn.clicked.connect(self._on_disconnect_clicked)
        bar.addWidget(self.disconnect_btn)

        bar.addSpacing(12)
        self.status_label = QtWidgets.QLabel("未连接")
        bar.addWidget(self.status_label)
        bar.addStretch(1)

        # Main split
        split = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)
        root.addWidget(split, 1)

        # Left: conversations
        left = QtWidgets.QWidget()
        left_layout = QtWidgets.QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(6)

        self.conv_list = QtWidgets.QListWidget()
        self.conv_list.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self.conv_list.currentItemChanged.connect(self._on_conv_changed)
        self.conv_list.setWordWrap(True)
        self.conv_list.setStyleSheet("QListWidget::item { padding: 6px; }")
        left_layout.addWidget(self.conv_list, 1)

        split.addWidget(left)
        split.setStretchFactor(0, 0)
        left.setMinimumWidth(200)
        left.setMaximumWidth(240)

        # Right: chat
        right = QtWidgets.QWidget()
        right_layout = QtWidgets.QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(6)

        self.chat_title = QtWidgets.QLabel("会话：广播")
        font = self.chat_title.font()
        font.setPointSize(font.pointSize() + 2)
        font.setBold(True)
        self.chat_title.setFont(font)
        right_layout.addWidget(self.chat_title)

        # Scrollable chat area (bubble widgets)
        self.chat_scroll = QtWidgets.QScrollArea()
        self.chat_scroll.setWidgetResizable(True)
        self.chat_scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.chat_scroll.setStyleSheet("QScrollArea { background: #F5F5F5; border: none; }")
        self.chat_container = QtWidgets.QWidget()
        self.chat_container.setStyleSheet("QWidget { background: #F5F5F5; }")
        self.chat_layout = QtWidgets.QVBoxLayout(self.chat_container)
        self.chat_layout.setContentsMargins(8, 8, 8, 8)
        self.chat_layout.setSpacing(4)
        self.chat_layout.addStretch(1)
        self.chat_scroll.setWidget(self.chat_container)
        right_layout.addWidget(self.chat_scroll, 1)

        # Input area: toolbar + text box + send button (bottom-right)
        input_area = QtWidgets.QWidget()
        input_area_layout = QtWidgets.QVBoxLayout(input_area)
        input_area_layout.setContentsMargins(0, 0, 0, 0)
        input_area_layout.setSpacing(6)

        tools_row = QtWidgets.QHBoxLayout()
        tools_row.setContentsMargins(0, 0, 0, 0)
        tools_row.setSpacing(6)

        self.file_btn = QtWidgets.QPushButton("文件")
        self.file_btn.setToolTip("发送任意文件")
        self.file_btn.clicked.connect(self._on_send_file_clicked)
        tools_row.addWidget(self.file_btn)

        self.image_btn = QtWidgets.QPushButton("图片")
        self.image_btn.setToolTip("发送图片文件")
        self.image_btn.clicked.connect(self._on_send_image_clicked)
        tools_row.addWidget(self.image_btn)

        self.media_btn = QtWidgets.QPushButton("音/视频")
        self.media_btn.setToolTip("发送音频或视频文件")
        self.media_btn.clicked.connect(self._on_send_media_clicked)
        tools_row.addWidget(self.media_btn)

        self.voice_btn = QtWidgets.QPushButton("语音")
        self.voice_btn.setToolTip("按住录音，松开发送")
        self.voice_btn.pressed.connect(self._on_voice_pressed)
        self.voice_btn.released.connect(self._on_voice_released)
        tools_row.addWidget(self.voice_btn)

        tools_row.addStretch(1)
        input_area_layout.addLayout(tools_row)

        self.input_edit = QtWidgets.QTextEdit()
        self.input_edit.setPlaceholderText("输入文字消息…")
        self.input_edit.setAcceptRichText(False)
        self.input_edit.setFixedHeight(90)
        self.input_edit.installEventFilter(self)
        input_area_layout.addWidget(self.input_edit, 1)

        send_row = QtWidgets.QHBoxLayout()
        send_row.addStretch(1)
        self.send_btn = QtWidgets.QPushButton("发送")
        self.send_btn.clicked.connect(self._on_send_clicked)
        send_row.addWidget(self.send_btn)
        input_area_layout.addLayout(send_row)

        right_layout.addWidget(input_area)

        # Bottom status
        self.file_status_label = QtWidgets.QLabel("")
        root.addWidget(self.file_status_label)

        split.addWidget(right)
        split.setStretchFactor(1, 1)

        # Initial refresh
        self._refresh_ui()

    # ===== controller bindings =====

    def closeEvent(self, event):  # noqa: N802
        try:
            self.controller.disconnect()
        finally:
            event.accept()

    def _choose_file(self) -> Optional[str]:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "选择要发送的文件")
        return path or None

    def _choose_image_file(self) -> Optional[str]:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self,
            "选择图片",
            "",
            "Images (*.png *.jpg *.jpeg *.gif *.bmp *.webp);;All Files (*)",
        )
        return path or None

    def _choose_media_file(self) -> Optional[str]:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self,
            "选择音/视频文件",
            "",
            "Media (*.mp3 *.wav *.aac *.flac *.m4a *.ogg *.wma *.mp4 *.avi *.mkv *.mov *.webm);;All Files (*)",
        )
        return path or None

    def _download_file(self, src_path: str, default_name: str = ""):
        if not src_path:
            return
        base = default_name or os.path.basename(src_path)
        dst, _ = QtWidgets.QFileDialog.getSaveFileName(self, "保存文件", base)
        if not dst:
            return
        try:
            shutil.copyfile(src_path, dst)
            if self.file_status_label is not None:
                self.file_status_label.setText(f"已保存: {dst}")
        except Exception as e:
            self._show_error(f"保存失败: {e}")

    # ===== actions =====

    def _on_connect_clicked(self):
        if self._connecting or self.controller.client.connected:
            return

        host = self.host_edit.text().strip()
        port_s = self.port_edit.text().strip()
        username = self.user_edit.text().strip()

        if not host:
            self._show_error("服务器地址不能为空")
            return
        if not port_s.isdigit():
            self._show_error("端口必须是数字")
            return
        port = int(port_s)
        if not (1 <= port <= 65535):
            self._show_error("端口范围应为 1-65535")
            return
        if not username:
            self._show_error("用户名不能为空")
            return

        self._connecting = True
        self.status_label.setText("正在连接...")
        self._set_connected(False, force_connect_disabled=True)

        # connect in background thread
        def run():
            ok = self.controller.connect(host, port, username)
            QtCore.QMetaObject.invokeMethod(
                self,
                "_on_connect_result",
                QtCore.Qt.ConnectionType.QueuedConnection,
                QtCore.Q_ARG(bool, ok),
            )
        QtCore.QThreadPool.globalInstance().start(_FnRunnable(run))

    @QtCore.Slot(bool)
    def _on_connect_result(self, ok: bool):
        self._connecting = False
        if ok:
            self.status_label.setText("已连接，等待登录...")
            QtCore.QTimer.singleShot(300, self._check_login_state)
        else:
            self.status_label.setText("连接失败")
            self._set_connected(False)

    def _check_login_state(self):
        if not self.controller.client.connected:
            return
        if self.controller.client.logged_in:
            self.status_label.setText("已登录")
            self._set_connected(True)
            self._refresh_ui()
        else:
            QtCore.QTimer.singleShot(200, self._check_login_state)

    def _on_disconnect_clicked(self):
        self.controller.disconnect()

    def _on_send_clicked(self):
        text = self.input_edit.toPlainText().strip()
        if not text:
            return
        if not self.controller.send_message(text):
            self._show_error("消息发送失败")
            return
        self.input_edit.clear()

    def _on_send_file_clicked(self):
        if not self.controller.send_file():
            # 失败原因会通过 on_error/on_file_status 提示
            return

    def _on_send_image_clicked(self):
        path = self._choose_image_file()
        if not path:
            return
        if not self.controller.send_file(path):
            return

    def _on_send_media_clicked(self):
        path = self._choose_media_file()
        if not path:
            return
        if not self.controller.send_file(path):
            return

    def _on_voice_pressed(self):
        self.controller.start_voice_recording()

    def _on_voice_released(self):
        self.controller.stop_voice_recording(send=True)

    def _on_conv_changed(self, current: QtWidgets.QListWidgetItem, previous: QtWidgets.QListWidgetItem):
        if not current:
            return
        key = current.data(QtCore.Qt.ItemDataRole.UserRole)
        if isinstance(key, str) and key:
            self.controller.switch_conversation(key)

    # ===== view updates =====

    def _set_connected(self, connected: bool, force_connect_disabled: bool = False):
        self.disconnect_btn.setEnabled(connected)
        self.connect_btn.setEnabled(False if force_connect_disabled else (not connected))
        self.host_edit.setEnabled(not connected)
        self.port_edit.setEnabled(not connected)
        self.user_edit.setEnabled(not connected)
        self.input_edit.setEnabled(connected)
        self.send_btn.setEnabled(connected)
        self.file_btn.setEnabled(connected)
        self.image_btn.setEnabled(connected)
        self.media_btn.setEnabled(connected)
        self.voice_btn.setEnabled(connected)

    def _set_status(self, s: str):
        self.status_label.setText(s)
        if s == "已断开":
            self._set_connected(False)

    def _set_file_status(self, s: str):
        self.file_status_label.setText(s)

    def _show_error(self, msg: str):
        QtWidgets.QMessageBox.critical(self, "错误", msg)

    def _refresh_ui(self):
        self._refresh_conversations()
        self._refresh_chat()

    def _refresh_conversations(self):
        convs = self.model.get_all_conversations()

        rows: list[_ConvRow] = []
        for c in convs:
            preview = c.get_last_message_preview()
            rows.append(_ConvRow(key=c.key, title=c.display_name, preview=preview, unread=c.unread_count))

        active_key = self.model.get_active_key()

        # 如果当前 active 不在列表里（例如用户离线被过滤），切到第一个可用会话
        keys = [c.key for c in convs]
        if keys and active_key not in keys:
            active_key = keys[0]
            self.controller.switch_conversation(active_key)

        self.conv_list.blockSignals(True)
        self.conv_list.clear()
        selected_row = 0
        for idx, row in enumerate(rows):
            text = row.title
            if row.unread > 0:
                text = f"{text}  ({row.unread})"

            item = QtWidgets.QListWidgetItem(text)
            item.setData(QtCore.Qt.ItemDataRole.UserRole, row.key)

            # second line preview (use tooltip + smaller font hint)
            if row.preview:
                item.setToolTip(row.preview)
                item.setText(f"{text}\n{row.preview}")

            item.setSizeHint(QtCore.QSize(0, 46))

            self.conv_list.addItem(item)

            if row.key == active_key:
                selected_row = idx

        if self.conv_list.count() > 0:
            self.conv_list.setCurrentRow(selected_row)

        self.conv_list.blockSignals(False)

    def _refresh_chat(self):
        conv = self.model.get_active_conversation()
        if not conv:
            self.chat_title.setText("会话：广播")
            self._clear_chat_widgets()
            return

        # 是否应滚动到底部：
        # - 用户本来就在底部（允许跟随新消息）
        # - 或者最后一条消息是自己发的（发送后强制看到最新消息）
        bar = self.chat_scroll.verticalScrollBar()
        was_at_bottom = bar.value() >= max(0, bar.maximum() - 20)
        last_is_me = bool(conv.messages and getattr(conv.messages[-1], "is_me", False))
        should_scroll = was_at_bottom or last_is_me

        if conv.key == "all":
            self.chat_title.setText("会话：广播")
        else:
            self.chat_title.setText(f"会话：{conv.display_name}")

        self._clear_chat_widgets()
        is_private = (conv.key != "all")
        last_minute_key: str | None = None
        for m in conv.messages:
            sender = m.sender or ""
            time_str = time.strftime("%H:%M", time.localtime(getattr(m, "timestamp", 0) or 0))
            if m.kind == "system":
                self._add_chat_widget(_BubbleFactory.system(m.text))
            elif m.kind == "text":
                if time_str and time_str != last_minute_key:
                    self._add_chat_widget(_BubbleFactory.time_line(time_str, is_me=m.is_me))
                    last_minute_key = time_str
                self._add_chat_widget(
                    _BubbleFactory.text(
                        m.text,
                        is_me=m.is_me,
                        sender=sender,
                        show_sender=(not is_private),
                    )
                )
            elif m.kind == "image":
                if time_str and time_str != last_minute_key:
                    self._add_chat_widget(_BubbleFactory.time_line(time_str, is_me=m.is_me))
                    last_minute_key = time_str
                if m.image_path:
                    self._add_chat_widget(_BubbleFactory.image(m.image_path, is_me=m.is_me, sender=sender, show_sender=(not is_private)))
                else:
                    self._add_chat_widget(_BubbleFactory.text("[图片]", is_me=m.is_me, sender=sender, show_sender=(not is_private)))
            elif m.kind == "audio":
                if time_str and time_str != last_minute_key:
                    self._add_chat_widget(_BubbleFactory.time_line(time_str, is_me=m.is_me))
                    last_minute_key = time_str
                self._add_chat_widget(
                    _BubbleFactory.audio(
                        duration=m.audio_duration,
                        on_play=lambda _=None, p=m.audio_path: self.controller.play_audio(p),
                        is_me=m.is_me,
                        sender=sender,
                        show_sender=(not is_private),
                    )
                )
            elif m.kind == "file":
                if time_str and time_str != last_minute_key:
                    self._add_chat_widget(_BubbleFactory.time_line(time_str, is_me=m.is_me))
                    last_minute_key = time_str
                filename = getattr(m, "file_name", "") or os.path.basename(getattr(m, "file_path", "") or "")
                size = int(getattr(m, "file_size", 0) or 0)
                path = getattr(m, "file_path", "")
                self._add_chat_widget(
                    _BubbleFactory.file(
                        filename,
                        size,
                        on_download=lambda _=None, p=path, n=filename: self._download_file(p, n),
                        is_me=m.is_me,
                        sender=sender,
                        show_sender=(not is_private),
                    )
                )
            elif m.kind == "media":
                if time_str and time_str != last_minute_key:
                    self._add_chat_widget(_BubbleFactory.time_line(time_str, is_me=m.is_me))
                    last_minute_key = time_str
                filename = getattr(m, "file_name", "") or os.path.basename(getattr(m, "file_path", "") or "")
                path = getattr(m, "file_path", "")
                self._add_chat_widget(
                    _BubbleFactory.media(
                        filename,
                        on_play=lambda _=None, p=path: self.controller.open_file(p, missing_msg="媒体文件不存在", fail_prefix="无法播放"),
                        is_me=m.is_me,
                        sender=sender,
                        show_sender=(not is_private),
                    )
                )
            else:
                if time_str and time_str != last_minute_key:
                    self._add_chat_widget(_BubbleFactory.time_line(time_str, is_me=m.is_me))
                    last_minute_key = time_str
                self._add_chat_widget(_BubbleFactory.text(m.text, is_me=m.is_me, sender=sender, show_sender=(not is_private)))

        # scroll to bottom (after layout settles)
        if should_scroll:
            QtCore.QTimer.singleShot(0, self._scroll_chat_to_bottom)
            QtCore.QTimer.singleShot(30, self._scroll_chat_to_bottom)

    def _clear_chat_widgets(self):
        # keep the final stretch
        while self.chat_layout.count() > 1:
            item = self.chat_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)

    def _add_chat_widget(self, w: QtWidgets.QWidget):
        self.chat_layout.insertWidget(self.chat_layout.count() - 1, w)

    def _scroll_chat_to_bottom(self):
        try:
            self.chat_container.adjustSize()
            QtWidgets.QApplication.processEvents()
        except Exception:
            pass
        bar = self.chat_scroll.verticalScrollBar()
        bar.setValue(bar.maximum())


def main(host: str = "127.0.0.1", port: int = 9999, username: str = ""):
    app = QtWidgets.QApplication([])
    win = ModernChatQt(default_host=host, default_port=port, default_username=username)
    win.show()
    app.exec()
