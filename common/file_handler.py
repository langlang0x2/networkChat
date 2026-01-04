"""
文件传输处理模块
"""

import os
import hashlib
import uuid
import base64
from pathlib import Path
from typing import Optional, Callable, Dict, BinaryIO
from dataclasses import dataclass, field

from .protocol import Protocol, MessageType


@dataclass
class FileTransferInfo:
    """文件传输信息"""
    file_id: str
    filename: str
    filesize: int
    checksum: str
    sender: str
    target: str
    total_chunks: int = 0
    received_chunks: int = 0
    file_path: Optional[Path] = None
    file_handle: Optional[BinaryIO] = None
    chunks_data: Dict[int, bytes] = field(default_factory=dict)
    
    @property
    def progress(self) -> float:
        """传输进度 (0.0 - 1.0)"""
        if self.total_chunks == 0:
            return 0.0
        return self.received_chunks / self.total_chunks
    
    @property
    def progress_percent(self) -> str:
        """进度百分比字符串"""
        return f"{self.progress * 100:.1f}%"
    
    def is_complete(self) -> bool:
        """是否传输完成"""
        return self.received_chunks >= self.total_chunks and self.total_chunks > 0


class FileHandler:
    """文件传输处理器"""
    
    CHUNK_SIZE = Protocol.CHUNK_SIZE
    
    def __init__(self, save_dir: Optional[str] = None):
        """
        初始化文件处理器
        
        Args:
            save_dir: 文件保存目录，默认为用户下载目录
        """
        if save_dir:
            self.save_dir = Path(save_dir)
        else:
            self.save_dir = Path.home() / "Downloads" / "NetworkChat"
        
        self.save_dir.mkdir(parents=True, exist_ok=True)
        
        # 正在传输的文件 {file_id: FileTransferInfo}
        self.transfers: Dict[str, FileTransferInfo] = {}
        
        # 进度回调
        self.on_progress: Optional[Callable[[FileTransferInfo], None]] = None
        self.on_complete: Optional[Callable[[FileTransferInfo], None]] = None
        self.on_error: Optional[Callable[[str, str], None]] = None
    
    @staticmethod
    def calculate_checksum(file_path: str) -> str:
        """计算文件MD5校验和"""
        md5 = hashlib.md5()
        with open(file_path, 'rb') as f:
            while chunk := f.read(8192):
                md5.update(chunk)
        return md5.hexdigest()
    
    @staticmethod
    def calculate_data_checksum(data: bytes) -> str:
        """计算数据MD5校验和"""
        return hashlib.md5(data).hexdigest()
    
    @staticmethod
    def generate_file_id() -> str:
        """生成文件传输ID"""
        return str(uuid.uuid4())
    
    def prepare_send(self, file_path: str, sender: str, target: str) -> Optional[FileTransferInfo]:
        """
        准备发送文件
        
        Args:
            file_path: 文件路径
            sender: 发送者
            target: 接收者
        
        Returns:
            文件传输信息
        """
        path = Path(file_path)
        if not path.exists():
            if self.on_error:
                self.on_error("", f"文件不存在: {file_path}")
            return None
        
        filesize = path.stat().st_size
        checksum = self.calculate_checksum(file_path)
        total_chunks = (filesize + self.CHUNK_SIZE - 1) // self.CHUNK_SIZE
        
        file_id = self.generate_file_id()
        
        info = FileTransferInfo(
            file_id=file_id,
            filename=path.name,
            filesize=filesize,
            checksum=checksum,
            sender=sender,
            target=target,
            total_chunks=total_chunks,
            file_path=path
        )
        
        self.transfers[file_id] = info
        return info
    
    def generate_file_chunks(self, file_id: str):
        """
        生成文件数据块 (生成器)
        
        Args:
            file_id: 文件传输ID
        
        Yields:
            (chunk_index, data) 元组
        """
        info = self.transfers.get(file_id)
        if not info or not info.file_path:
            return
        
        with open(info.file_path, 'rb') as f:
            chunk_index = 0
            while True:
                data = f.read(self.CHUNK_SIZE)
                if not data:
                    break
                yield chunk_index, data
                chunk_index += 1
                info.received_chunks = chunk_index
                
                if self.on_progress:
                    self.on_progress(info)
    
    def prepare_receive(self, file_id: str, filename: str, filesize: int, 
                        checksum: str, sender: str, target: str) -> FileTransferInfo:
        """
        准备接收文件
        
        Args:
            file_id: 文件传输ID
            filename: 文件名
            filesize: 文件大小
            checksum: MD5校验和
            sender: 发送者
            target: 接收者
        
        Returns:
            文件传输信息
        """
        total_chunks = (filesize + self.CHUNK_SIZE - 1) // self.CHUNK_SIZE
        
        # 确保文件名唯一
        save_path = self.save_dir / filename
        counter = 1
        while save_path.exists():
            stem = Path(filename).stem
            suffix = Path(filename).suffix
            save_path = self.save_dir / f"{stem}_{counter}{suffix}"
            counter += 1
        
        info = FileTransferInfo(
            file_id=file_id,
            filename=filename,
            filesize=filesize,
            checksum=checksum,
            sender=sender,
            target=target,
            total_chunks=total_chunks,
            file_path=save_path
        )
        
        self.transfers[file_id] = info
        return info
    
    def receive_chunk(self, file_id: str, chunk_index: int, data: bytes) -> bool:
        """
        接收文件数据块
        
        Args:
            file_id: 文件传输ID
            chunk_index: 块索引
            data: 数据块
        
        Returns:
            是否成功
        """
        info = self.transfers.get(file_id)
        if not info:
            return False
        
        # 存储数据块
        info.chunks_data[chunk_index] = data
        info.received_chunks = len(info.chunks_data)
        
        if self.on_progress:
            self.on_progress(info)
        
        return True
    
    def finalize_receive(self, file_id: str) -> bool:
        """
        完成文件接收，写入磁盘
        
        Args:
            file_id: 文件传输ID
        
        Returns:
            是否成功
        """
        info = self.transfers.get(file_id)
        if not info or not info.file_path:
            return False
        
        try:
            # 按顺序写入所有数据块
            with open(info.file_path, 'wb') as f:
                for i in range(info.total_chunks):
                    if i in info.chunks_data:
                        f.write(info.chunks_data[i])
                    else:
                        if self.on_error:
                            self.on_error(file_id, f"缺少数据块 {i}")
                        return False
            
            # 验证校验和
            actual_checksum = self.calculate_checksum(str(info.file_path))
            if actual_checksum != info.checksum:
                if self.on_error:
                    self.on_error(file_id, "文件校验失败")
                # 删除损坏的文件
                info.file_path.unlink(missing_ok=True)
                return False
            
            # 清理内存中的数据块
            info.chunks_data.clear()
            
            if self.on_complete:
                self.on_complete(info)
            
            return True
            
        except Exception as e:
            if self.on_error:
                self.on_error(file_id, str(e))
            return False
    
    def cancel_transfer(self, file_id: str):
        """取消文件传输"""
        info = self.transfers.pop(file_id, None)
        if info:
            info.chunks_data.clear()
            # 如果是接收中的文件，删除不完整的文件
            if info.file_path and info.file_path.exists():
                try:
                    info.file_path.unlink()
                except:
                    pass
    
    def get_transfer_info(self, file_id: str) -> Optional[FileTransferInfo]:
        """获取传输信息"""
        return self.transfers.get(file_id)
    
    def cleanup_completed(self):
        """清理已完成的传输"""
        completed = [fid for fid, info in self.transfers.items() if info.is_complete()]
        for fid in completed:
            del self.transfers[fid]
