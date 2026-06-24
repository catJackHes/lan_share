#!/usr/bin/env python3
"""测试下载控制功能的脚本"""

import requests
import os
import time

def test_admin_control():
    # 测试URL（请根据实际IP和端口修改）
    BASE_URL = "http://localhost:8000"
    
    # 首先获取管理员密钥（从日志文件中读取）
    share_dir = os.path.join(os.path.expanduser("~"), "LanShare")
    log_file = os.path.join(share_dir, ".admin.log")
    
    admin_secret = None
    if os.path.exists(log_file):
        with open(log_file, 'r', encoding='utf-8') as f:
            lines = f.readlines()
            for line in lines:
                if "管理员密钥:" in line:
                    admin_secret = line.split(":")[1].strip()
                    break
    
    if not admin_secret:
        print("❌ 无法获取管理员密钥，请确保服务已启动")
        return
    
    print(f"管理员密钥: {admin_secret}")
    
    # 测试命令
    commands = [
        ("查看状态", f"{BASE_URL}/admin?secret={admin_secret}&cmd=list_forbidden"),
        ("禁用下载", f"{BASE_URL}/admin?secret={admin_secret}&cmd=disable_download"),
        ("禁止特定文件", f"{BASE_URL}/admin?secret={admin_secret}&cmd=forbid_file&file=test.txt"),
        ("查看状态", f"{BASE_URL}/admin?secret={admin_secret}&cmd=list_forbidden"),
        ("启用下载", f"{BASE_URL}/admin?secret={admin_secret}&cmd=enable_download"),
    ]
    
    for desc, url in commands:
        try:
            print(f"\n🔄 测试: {desc}")
            response = requests.get(url, timeout=5)
            print(f"状态码: {response.status_code}")
            if response.status_code == 200:
                print(f"响应: 操作成功")
            else:
                print(f"响应: {response.text[:200]}")
        except Exception as e:
            print(f"❌ 错误: {e}")
        
        time.sleep(1)  # 避免请求过快

if __name__ == "__main__":
    print("🧪 开始测试下载控制功能...")
    test_admin_control()
    print("\n✅ 测试完成")