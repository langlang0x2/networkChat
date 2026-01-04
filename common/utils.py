"""
通用工具函数
"""

import socket
import re
from typing import Optional, Tuple


def get_local_ip() -> str:
    """获取本机局域网IP地址"""
    try:
        # 创建UDP socket连接到外部地址来获取本机IP
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def validate_ip(ip: str) -> bool:
    """验证IP地址格式"""
    pattern = r'^(\d{1,3}\.){3}\d{1,3}$'
    if not re.match(pattern, ip):
        return False
    
    parts = ip.split('.')
    for part in parts:
        if int(part) > 255:
            return False
    return True


def validate_port(port: int) -> bool:
    """验证端口号"""
    return 1 <= port <= 65535


def validate_username(username: str) -> Tuple[bool, str]:
    """
    验证用户名
    
    Returns:
        (是否有效, 错误信息)
    """
    if not username:
        return False, "用户名不能为空"
    
    if len(username) < 2:
        return False, "用户名至少2个字符"
    
    if len(username) > 20:
        return False, "用户名最多20个字符"
    
    # 只允许字母、数字、中文、下划线
    if not re.match(r'^[\w\u4e00-\u9fa5]+$', username):
        return False, "用户名只能包含字母、数字、中文和下划线"
    
    # 保留名称
    reserved = ['all', 'system', 'admin', 'server', '系统', '管理员']
    if username.lower() in reserved:
        return False, "该用户名为保留名称"
    
    return True, ""


def parse_address(address: str, default_port: int = 9999) -> Tuple[str, int]:
    """
    解析地址字符串
    
    Args:
        address: 地址字符串，格式 "ip:port" 或 "ip"
        default_port: 默认端口
    
    Returns:
        (ip, port)
    """
    if ':' in address:
        parts = address.rsplit(':', 1)
        ip = parts[0]
        try:
            port = int(parts[1])
        except ValueError:
            port = default_port
    else:
        ip = address
        port = default_port
    
    return ip, port


def format_time(timestamp: float) -> str:
    """格式化时间戳"""
    import time
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(timestamp))


def format_time_short(timestamp: float) -> str:
    """格式化时间戳（短格式）"""
    import time
    return time.strftime("%H:%M:%S", time.localtime(timestamp))


def is_image_file(filename: str) -> bool:
    """判断是否为图片文件"""
    image_extensions = {'.jpg', '.jpeg', '.png', '.gif', '.bmp', '.webp', '.ico'}
    ext = filename.lower().rsplit('.', 1)[-1] if '.' in filename else ''
    return f'.{ext}' in image_extensions


def is_media_file(filename: str) -> bool:
    """判断是否为媒体文件"""
    media_extensions = {
        '.mp3', '.wav', '.flac', '.aac', '.ogg',  # 音频
        '.mp4', '.avi', '.mkv', '.mov', '.wmv', '.flv'  # 视频
    }
    ext = filename.lower().rsplit('.', 1)[-1] if '.' in filename else ''
    return f'.{ext}' in media_extensions
