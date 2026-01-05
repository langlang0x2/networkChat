# NetworkChat（局域网聊天）

Python 实现的局域网 Client/Server 聊天程序，使用 TCP 套接字通信，支持：

- 广播聊天
- 私聊（`@用户名 消息`）
- 在线用户列表（`/users`）
- 文件传输（`/file 文件路径`，基于分块+base64）

## 目录结构

- `server/`：服务器端
- `client/`：客户端（命令行版）
- `common/`：协议与消息定义、文件处理

## 运行环境

- Python 3.9+（建议 3.10/3.11）
- 无第三方依赖（基础聊天/文件/图片预览）

### 可选：音视频在 GUI 内播放

若需要在 GUI 程序内直接播放音视频（不依赖系统默认播放器窗口），需要：

- 安装 VLC（提供 libvlc）
- 安装 Python 绑定：`pip install python-vlc`

## 快速开始（Windows / Linux / openEuler 均可）

在项目根目录 `networkChat/` 下执行。

### 1) 启动服务器

方式 A（推荐，顶层入口）：

```bash
python run_server.py -H 0.0.0.0 -p 9999
```

方式 B（直接运行模块入口）：

```bash
python server/main.py -H 0.0.0.0 -p 9999
```

服务器启动后会打印局域网 IP，局域网内其他机器用该 IP 连接。

### 2) 启动客户端（命令行）

方式 A（推荐，顶层入口）：

```bash
python run_client_cli.py -s 127.0.0.1 -p 9999 -u alice
```

方式 B：

```bash
python client/cli.py -s 127.0.0.1 -p 9999 -u alice
```

### 3) 启动客户端（图形界面 GUI）

方式 A（推荐，顶层入口）：

```bash
python run_client_gui.py -s 127.0.0.1 -p 9999 -u alice
```

方式 B：

```bash
python client/gui.py
```

GUI 里支持：连接/断开、消息收发、在线用户列表、发送文件。

在另一台机器/另一个终端再启动一个客户端（比如 `-u bob`），即可聊天。

## 客户端命令

- 直接输入：发送广播
- `@用户名 消息`：发送私聊
- `/users`：查看在线用户
- `/file 文件路径`：发送文件（默认广播给除自己外的所有在线用户）
- `/quit`：退出

## 协议简述

- 帧格式：`MAGIC(4) + Type(1) + Length(4) + Payload(N)`
- `Payload` 为 JSON（UTF-8）。文件数据块使用 JSON 携带 base64 字符串。

## 已知限制（实验可接受）

- 文件接收端会先把分块缓存在内存，文件较大时会占用较多内存。
- 文件传输当前默认自动接收（未做“同意/拒绝”交互）。
