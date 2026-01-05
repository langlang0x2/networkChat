#!/usr/bin/env python3
"""Tkinter 图形化聊天客户端。

- 无第三方依赖
- 通过 Queue + after() 保证 UI 线程安全更新
"""

from __future__ import annotations

import os
import sys
import threading
import queue
from dataclasses import dataclass
from typing import Optional, List, Tuple, Any

import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from tkinter.scrolledtext import ScrolledText

# 添加项目根目录到路径（与 CLI 保持一致的方式）
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from client.client import ChatClient
from common.message import Message


@dataclass(frozen=True)
class UiEvent:
    """跨线程传递的 UI 事件。"""

    type: str
    payload: Any = None


class ChatGuiApp:
    def __init__(
        self,
        root: tk.Tk,
        default_host: str = "127.0.0.1",
        default_port: int = 9999,
        default_username: str = "",
    ):
        self.root = root
        self.root.title("NetworkChat")

        self.client = ChatClient()

        self._ui_queue: "queue.Queue[UiEvent]" = queue.Queue()
        self._connecting = False

        # === 状态变量 ===
        self.host_var = tk.StringVar(value=default_host)
        self.port_var = tk.StringVar(value=str(default_port))
        self.username_var = tk.StringVar(value=default_username)

        self.target_var = tk.StringVar(value="all")
        self.status_var = tk.StringVar(value="未连接")
        self.file_status_var = tk.StringVar(value="")

        self._broadcast_label = "all (广播)"

        # 绑定回调（注意：这些回调会在接收线程中被调用，不能直接更新 Tk 组件）
        self.client.on_message = lambda m: self._ui_queue.put(UiEvent("message", m))
        self.client.on_user_list = lambda users: self._ui_queue.put(UiEvent("users", users))
        self.client.on_error = lambda err: self._ui_queue.put(UiEvent("error", err))
        self.client.on_disconnect = lambda: self._ui_queue.put(UiEvent("disconnect"))
        self.client.on_file_progress = lambda info: self._ui_queue.put(UiEvent("file_progress", info))
        self.client.on_file_complete = lambda info: self._ui_queue.put(UiEvent("file_complete", info))

        self._build_ui()
        self._set_connected_ui(False)

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(100, self._process_ui_queue)

    # ===== UI 构建 =====

    def _build_ui(self):
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(1, weight=1)

        # 顶部：连接区
        conn = ttk.Frame(self.root, padding=(10, 10, 10, 0))
        conn.grid(row=0, column=0, sticky="ew")
        for i in range(10):
            conn.columnconfigure(i, weight=0)
        conn.columnconfigure(9, weight=1)

        ttk.Label(conn, text="服务器").grid(row=0, column=0, sticky="w")
        self.host_entry = ttk.Entry(conn, textvariable=self.host_var, width=16)
        self.host_entry.grid(row=0, column=1, padx=(6, 10), sticky="w")

        ttk.Label(conn, text="端口").grid(row=0, column=2, sticky="w")
        self.port_entry = ttk.Entry(conn, textvariable=self.port_var, width=7)
        self.port_entry.grid(row=0, column=3, padx=(6, 10), sticky="w")

        ttk.Label(conn, text="用户名").grid(row=0, column=4, sticky="w")
        self.username_entry = ttk.Entry(conn, textvariable=self.username_var, width=14)
        self.username_entry.grid(row=0, column=5, padx=(6, 10), sticky="w")

        self.connect_btn = ttk.Button(conn, text="连接", command=self._on_connect_clicked)
        self.connect_btn.grid(row=0, column=6, padx=(0, 6), sticky="w")

        self.disconnect_btn = ttk.Button(conn, text="断开", command=self._on_disconnect_clicked)
        self.disconnect_btn.grid(row=0, column=7, padx=(0, 10), sticky="w")

        ttk.Label(conn, textvariable=self.status_var, foreground="#666").grid(
            row=0, column=9, sticky="e"
        )

        # 中部：左右分区
        mid = ttk.Frame(self.root, padding=(10, 10))
        mid.grid(row=1, column=0, sticky="nsew")
        mid.columnconfigure(1, weight=1)
        mid.rowconfigure(0, weight=1)

        # 左：用户列表
        left = ttk.Frame(mid)
        left.grid(row=0, column=0, sticky="ns")
        left.rowconfigure(1, weight=1)

        ttk.Label(left, text="在线用户").grid(row=0, column=0, sticky="w")
        self.users_list = tk.Listbox(left, height=18, width=18)
        self.users_list.grid(row=1, column=0, sticky="ns")
        self.users_list.bind("<<ListboxSelect>>", self._on_user_selected)

        self.refresh_btn = ttk.Button(left, text="刷新", command=self._request_user_list)
        self.refresh_btn.grid(row=2, column=0, pady=(6, 0), sticky="ew")

        # 右：聊天显示
        right = ttk.Frame(mid)
        right.grid(row=0, column=1, padx=(10, 0), sticky="nsew")
        right.columnconfigure(0, weight=1)
        right.rowconfigure(0, weight=1)

        self.chat_text = ScrolledText(right, height=18, wrap="word", state="disabled")
        self.chat_text.grid(row=0, column=0, sticky="nsew")

        # 底部：输入/发送
        bottom = ttk.Frame(self.root, padding=(10, 0, 10, 10))
        bottom.grid(row=2, column=0, sticky="ew")
        bottom.columnconfigure(1, weight=1)

        ttk.Label(bottom, text="目标").grid(row=0, column=0, sticky="w")
        self.target_combo = ttk.Combobox(bottom, textvariable=self.target_var, values=["all"], width=14)
        self.target_combo.state(["readonly"])
        self.target_combo.grid(row=0, column=1, padx=(6, 10), sticky="w")

        self.msg_entry = ttk.Entry(bottom)
        self.msg_entry.grid(row=0, column=2, sticky="ew")
        self.msg_entry.bind("<Return>", lambda e: self._on_send_clicked())

        self.send_btn = ttk.Button(bottom, text="发送", command=self._on_send_clicked)
        self.send_btn.grid(row=0, column=3, padx=(10, 6), sticky="e")

        self.file_btn = ttk.Button(bottom, text="发送文件", command=self._on_send_file_clicked)
        self.file_btn.grid(row=0, column=4, sticky="e")

        # 最底部：文件状态
        status = ttk.Frame(self.root, padding=(10, 0, 10, 8))
        status.grid(row=3, column=0, sticky="ew")
        status.columnconfigure(0, weight=1)
        ttk.Label(status, textvariable=self.file_status_var, foreground="#666").grid(
            row=0, column=0, sticky="w"
        )

    # ===== UI 行为 =====

    def _set_connected_ui(self, connected: bool):
        if connected:
            self.connect_btn.state(["disabled"])
            self.disconnect_btn.state(["!disabled"])
            self.refresh_btn.state(["!disabled"])
            self.send_btn.state(["!disabled"])
            self.file_btn.state(["!disabled"])
            self.msg_entry.state(["!disabled"])
            self.target_combo.state(["readonly"])

            self.host_entry.state(["disabled"])
            self.port_entry.state(["disabled"])
            self.username_entry.state(["disabled"])
        else:
            self.connect_btn.state(["!disabled"])
            self.disconnect_btn.state(["disabled"])
            self.refresh_btn.state(["disabled"])
            self.send_btn.state(["disabled"])
            self.file_btn.state(["disabled"])
            self.msg_entry.state(["disabled"])
            self.target_combo.state(["disabled"])

            self.host_entry.state(["!disabled"])
            self.port_entry.state(["!disabled"])
            self.username_entry.state(["!disabled"])

            self.target_var.set("all")
            self.target_combo.configure(values=["all"])
            self.users_list.delete(0, tk.END)

    def _append_chat_line(self, text: str):
        self.chat_text.configure(state="normal")
        self.chat_text.insert(tk.END, text + "\n")
        self.chat_text.see(tk.END)
        self.chat_text.configure(state="disabled")

    def _on_connect_clicked(self):
        if self._connecting or self.client.connected:
            return

        host = self.host_var.get().strip()
        port_str = self.port_var.get().strip()
        username = self.username_var.get().strip()

        if not host:
            messagebox.showwarning("提示", "服务器地址不能为空")
            return
        if not port_str.isdigit():
            messagebox.showwarning("提示", "端口必须是数字")
            return
        port = int(port_str)
        if not (1 <= port <= 65535):
            messagebox.showwarning("提示", "端口范围应为 1-65535")
            return
        if not username:
            messagebox.showwarning("提示", "用户名不能为空")
            return

        self._connecting = True
        self.status_var.set("正在连接...")
        self.connect_btn.state(["disabled"])

        thread = threading.Thread(target=self._connect_worker, args=(host, port, username), daemon=True)
        thread.start()

    def _connect_worker(self, host: str, port: int, username: str):
        ok = self.client.connect(host, port, username)
        self._ui_queue.put(UiEvent("connect_result", ok))

    def _on_disconnect_clicked(self):
        self.client.disconnect()

    def _on_send_clicked(self):
        content = self.msg_entry.get().strip()
        if not content:
            return
        if not (self.client.connected and self.client.logged_in):
            messagebox.showwarning("提示", "未连接或尚未登录")
            return

        target = self.target_var.get().strip() or "all"
        ok = self.client.send_message(content, target=target)
        if not ok:
            messagebox.showerror("发送失败", "消息发送失败")
            return

        self.msg_entry.delete(0, tk.END)

    def _on_send_file_clicked(self):
        if not (self.client.connected and self.client.logged_in):
            messagebox.showwarning("提示", "未连接或尚未登录")
            return

        file_path = filedialog.askopenfilename(title="选择要发送的文件")
        if not file_path:
            return

        target = self.target_var.get().strip() or "all"
        ok = self.client.send_file(file_path, target=target)
        if not ok:
            messagebox.showerror("发送失败", "文件发送失败")
            return

        self.file_status_var.set(f"开始发送文件: {os.path.basename(file_path)}")

    def _request_user_list(self):
        if self.client.connected:
            self.client.request_user_list()

    def _on_user_selected(self, _event=None):
        # 选择用户后，默认切换为私聊目标
        selection = self.users_list.curselection()
        if not selection:
            return
        user = self.users_list.get(selection[0])
        if not user:
            return

        if user == self._broadcast_label:
            self.target_var.set("all")
        else:
            self.target_var.set(user)

    def _on_close(self):
        try:
            self.client.disconnect()
        finally:
            self.root.destroy()

    # ===== 事件处理（UI 线程） =====

    def _process_ui_queue(self):
        try:
            while True:
                event = self._ui_queue.get_nowait()
                self._handle_ui_event(event)
        except queue.Empty:
            pass
        finally:
            self.root.after(100, self._process_ui_queue)

    def _handle_ui_event(self, event: UiEvent):
        et = event.type

        if et == "connect_result":
            self._connecting = False
            if event.payload:
                self._set_connected_ui(True)
                self.status_var.set("已连接，等待登录确认...")
                self._append_chat_line("[系统] 已连接到服务器")
                self._request_user_list()
                self.root.after(300, self._poll_login_state)
            else:
                self._set_connected_ui(False)
                self.status_var.set("连接失败")
                self.connect_btn.state(["!disabled"])

        elif et == "disconnect":
            self._set_connected_ui(False)
            self.status_var.set("已断开")
            self.file_status_var.set("")
            self._append_chat_line("[系统] 已断开连接")

        elif et == "users":
            users: List[str] = event.payload or []
            self._update_users(users)

        elif et == "message":
            msg: Message = event.payload
            self._append_chat_line(msg.to_display_string())

        elif et == "error":
            err: str = event.payload or "未知错误"
            self.status_var.set("发生错误")
            messagebox.showerror("错误", err)

        elif et == "file_progress":
            info = event.payload
            try:
                self.file_status_var.set(f"文件传输: {info.filename} - {info.progress_percent}")
            except Exception:
                self.file_status_var.set("文件传输中...")

        elif et == "file_complete":
            info = event.payload
            try:
                self.file_status_var.set(f"文件接收完成: {info.file_path}")
            except Exception:
                self.file_status_var.set("文件接收完成")

    def _poll_login_state(self):
        if not self.client.connected:
            return
        if self.client.logged_in:
            self.status_var.set("已登录")
            return
        # 继续等待
        self.root.after(300, self._poll_login_state)

    def _update_users(self, users: List[str]):
        # GUI 列表里过滤掉自己（更符合直觉）
        me = self.client.username or ""
        display_users = [u for u in users if u and u != me]

        self.users_list.delete(0, tk.END)
        # 在用户列表里提供一个明确的“广播”入口，便于从私聊切回广播
        self.users_list.insert(tk.END, self._broadcast_label)
        for u in display_users:
            self.users_list.insert(tk.END, u)

        combo_values = ["all"] + display_users
        self.target_combo.configure(values=combo_values)
        if self.target_var.get() not in combo_values:
            self.target_var.set("all")


def main(host: str = "127.0.0.1", port: int = 9999, username: str = ""):
    root = tk.Tk()

    # ttk 在 Windows 下默认主题可用
    try:
        style = ttk.Style(root)
        if "vista" in style.theme_names():
            style.theme_use("vista")
    except Exception:
        pass

    app = ChatGuiApp(root, default_host=host, default_port=port, default_username=username)
    root.minsize(720, 420)
    root.mainloop()


if __name__ == "__main__":
    main()
