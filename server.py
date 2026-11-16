"""Echo of Her — 入口（保持向后兼容）"""
import sys
import os

# 确保项目根目录在 sys.path 中（支持 python server.py 直接运行）
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from src.server import main

if __name__ == "__main__":
    main()
