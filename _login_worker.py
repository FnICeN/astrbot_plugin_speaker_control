#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
登录工作脚本，在子进程中执行登录流程
"""
import sys
import os
import time
from pathlib import Path
import logging

# 配置日志
logging.basicConfig(level=logging.INFO, encoding='utf-8')
logging.getLogger("mijiaAPI").setLevel(logging.INFO)

# 强制设置 stdout 编码为 UTF-8
if sys.stdout.encoding != 'utf-8':
    sys.stdout.reconfigure(encoding='utf-8')
if sys.stderr.encoding != 'utf-8':
    sys.stderr.reconfigure(encoding='utf-8')

from mijiaAPI import mijiaAPI


def main():
    if len(sys.argv) != 2:
        print("Usage: python _login_worker.py <auth_path>", flush=True)
        sys.exit(1)
    
    auth_path = Path(sys.argv[1])
    print("[WORKER] 开始初始化认证环境。", flush=True)
    
    try:
        # 确保目录存在
        auth_path.parent.mkdir(parents=True, exist_ok=True)
        
        api = mijiaAPI(auth_path)
        print("[WORKER] API 实例已创建，正在请求小米服务器...", flush=True)
        
        # 执行登录
        result = api.login()
        print("[WORKER] 登录成功", flush=True)
        print("[WORKER_SUCCESS] 授权完毕。", flush=True)
        
        sys.exit(0)
    except Exception as e:
        print(f"[WORKER_ERROR] 登录流程失败: {type(e).__name__}: {e}", flush=True)
        sys.exit(1)


if __name__ == "__main__":
    main()