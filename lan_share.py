import os
import socket
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import ThreadingMixIn
from datetime import datetime
import threading
from io import BytesIO
import hashlib
import time
import json
from string import Template

# 配置参数
SHARE_DIR = os.path.join(os.path.expanduser("~"), "LanShare")  # 共享文件夹路径
PORT = 8000  # 服务端口
MAX_THREADS = 50  # 最大并发线程数（防止线程过多导致资源耗尽）
REQUEST_TIMEOUT = 30  # 请求超时时间（秒）
CHUNK_SIZE = 1024 * 1024  # 大文件分块传输大小（1MB/块）

# 下载控制配置
ADMIN_SECRET = hashlib.md5(f"admin_secret_{time.time()}".encode()).hexdigest()[:16]  # 管理员密钥（随机生成）
DOWNLOAD_DISABLED = False  # 全局下载开关
DELETE_ENABLED = False  # 文件删除功能开关（默认关闭）
FORBIDDEN_FILES = set()  # 禁止下载的文件列表
ADMIN_LOG_FILE = os.path.join(SHARE_DIR, ".admin.log")  # 管理员操作日志
# 允许执行管理员命令的设备IP白名单（为空表示不限制）。可通过环境变量 ADMIN_ALLOWED_IPS 配置，逗号分隔
ADMIN_ALLOWED_IPS = set(ip.strip() for ip in os.environ.get("ADMIN_ALLOWED_IPS", "").split(",") if ip.strip())
# 是否信任反向代理的 X-Forwarded-For 头（默认不信任，避免被伪造）
ADMIN_TRUST_PROXY = os.environ.get("ADMIN_TRUST_PROXY", "false").lower() in ("1", "true", "yes")

# 确保共享目录存在
os.makedirs(SHARE_DIR, exist_ok=True)

# 确保管理员日志文件存在
if not os.path.exists(ADMIN_LOG_FILE):
    with open(ADMIN_LOG_FILE, 'w', encoding='utf-8') as f:
        f.write(f"管理员日志 - 启动时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
        f.write(f"管理员密钥: {ADMIN_SECRET}\n")
        f.write("=" * 60 + "\n")

# 并发控制与连接状态监控（线程安全）
thread_semaphore = threading.Semaphore(MAX_THREADS)
current_connections = 0  # 当前已连接数（正在处理的请求数）
client_ips = set()  # 连接者IP集合（去重）
connection_lock = threading.Lock()  # 线程锁：保证计数和IP记录的线程安全


def get_local_ip():
    """获取本机局域网IP地址"""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def log_admin_action(action, details=""):
    """记录管理员操作日志"""
    try:
        with open(ADMIN_LOG_FILE, 'a', encoding='utf-8') as f:
            timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            f.write(f"[{timestamp}] {action} - {details}\n")
    except Exception:
        pass  # 日志写入失败不影响主要功能


def verify_admin_secret(path, params):
    """验证管理员密钥"""
    # 从URL参数中获取密钥
    secret = params.get('secret', [''])[0]
    return secret == ADMIN_SECRET


def handle_admin_command(path, params):
    """处理管理员命令"""
    global DOWNLOAD_DISABLED, FORBIDDEN_FILES, DELETE_ENABLED
    
    command = params.get('cmd', [''])[0]
    
    if command == 'disable_download':
        DOWNLOAD_DISABLED = True
        log_admin_action("禁用下载", "所有文件下载已禁用")
        return True, "下载功能已禁用"
    
    elif command == 'enable_download':
        DOWNLOAD_DISABLED = False
        log_admin_action("启用下载", "所有文件下载已启用")
        return True, "下载功能已启用"
    
    elif command == 'forbid_file':
        filename = params.get('file', [''])[0]
        if filename:
            FORBIDDEN_FILES.add(filename)
            log_admin_action("禁止文件", f"文件 {filename} 已被禁止下载")
            return True, f"文件 {filename} 已加入禁止下载列表"
    
    elif command == 'allow_file':
        filename = params.get('file', [''])[0]
        if filename and filename in FORBIDDEN_FILES:
            FORBIDDEN_FILES.remove(filename)
            log_admin_action("允许文件", f"文件 {filename} 已允许下载")
            return True, f"文件 {filename} 已从禁止列表移除"
    
    elif command == 'enable_delete':
        DELETE_ENABLED = True
        log_admin_action("启用删除功能", "文件删除功能已开启")
        return True, "文件删除功能已启用"
    
    elif command == 'disable_delete':
        DELETE_ENABLED = False
        log_admin_action("禁用删除功能", "文件删除功能已关闭")
        return True, "文件删除功能已禁用"
    
    elif command == 'list_forbidden':
        files_list = ", ".join(list(FORBIDDEN_FILES)) if FORBIDDEN_FILES else "无"
        status = "已禁用" if DOWNLOAD_DISABLED else "已启用"
        delete_status = "已启用" if DELETE_ENABLED else "已禁用"
        return True, f"下载状态: {status}, 删除状态: {delete_status}, 禁止文件: {files_list}"
    
    return False, "未知命令"


class ThreadedHTTPServer(ThreadingMixIn, HTTPServer):
    """多线程HTTP服务器，设置超时和线程限制"""
    daemon_threads = True  # 守护线程：主程序退出时自动关闭子线程
    timeout = REQUEST_TIMEOUT  # 连接超时

    def __init__(self, server_address, RequestHandlerClass):
        super().__init__(server_address, RequestHandlerClass)
        self.allow_reuse_address = True  # 允许端口复用


class FileShareHandler(BaseHTTPRequestHandler):
    """支持并发的文件共享请求处理器，新增连接状态监控"""

    # 关闭不必要的日志输出，减少IO开销
    def log_message(self, format, *args):
        return

    def _send_response(self, status_code, content_type="text/html; charset=utf-8", content=b""):
        """发送HTTP响应"""
        self.send_response(status_code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def _get_client_ip(self):
        """获取客户端IP地址（处理代理情况）"""
        client_ip = self.client_address[0]
        # 若存在反向代理，可从X-Forwarded-For头获取真实IP（仅当启用信任代理时）
        x_forwarded_for = self.headers.get("X-Forwarded-For")
        if x_forwarded_for and ADMIN_TRUST_PROXY:
            client_ip = x_forwarded_for.split(",")[0].strip()
        return client_ip

    def _update_connection_status(self, is_increment):
        """更新连接状态（线程安全）"""
        global current_connections
        client_ip = self._get_client_ip()

        with connection_lock:
            # 增加/减少当前连接数
            if is_increment:
                current_connections += 1
                client_ips.add(client_ip)  # 记录客户端IP
            else:
                if current_connections > 0:
                    current_connections -= 1

    def _list_files(self):
        """生成文件列表HTML（使用独立模板文件）"""
        files = []
        # 批量读取目录，减少系统调用
        try:
            dir_items = os.listdir(SHARE_DIR)
        except OSError:
            dir_items = []

        for item in dir_items:
            item_path = os.path.join(SHARE_DIR, item)
            try:
                is_dir = os.path.isdir(item_path)
                size = os.path.getsize(item_path) if not is_dir else "-"
                mtime = datetime.fromtimestamp(os.path.getmtime(item_path)).strftime("%Y-%m-%d %H:%M")
                files.append((item, is_dir, size, mtime))
            except OSError:
                continue  # 跳过无权限的文件/文件夹

        # 拼接连接者IP列表
        ip_list = "<br>".join(sorted(client_ips)) if client_ips else "暂无连接"
        # 当前连接数/最大并发数
        connection_info = f"{current_connections}/{MAX_THREADS}"

        # 生成文件行
        file_rows = ""
        for name, is_dir, size, mtime in files:
            file_type = "文件夹" if is_dir else "文件"
            size_str = f"{size / 1024:.2f} KB" if size != "-" and size > 1024 else f"{size} B" if size != "-" else "-"
            
            # 生成删除按钮（仅在删除功能开启且不是文件夹时显示）
            delete_button = ""
            if DELETE_ENABLED and not is_dir:
                delete_button = f'<button onclick="confirmDelete(\'{name}\')" class="delete-btn">删除</button>'
            
            file_rows += f"""
                <tr>
                    <td><a href="/{urllib.parse.quote(name)}">{name}</a></td>
                    <td>{file_type}</td>
                    <td>{size_str}</td>
                    <td>{mtime}</td>
                    {f'<td>{delete_button}</td>' if DELETE_ENABLED else ''}
                </tr>
            """

        # 读取HTML模板
        template_path = os.path.join(os.path.dirname(__file__), 'templates', 'file_list.html')
        try:
            with open(template_path, 'r', encoding='utf-8') as f:
                template = f.read()
        except FileNotFoundError:
            # 如果模板文件不存在，返回简单的HTML
            return self._generate_simple_html(files, connection_info, ip_list, file_rows)

        # 替换模板变量
        tpl = Template(template)
        html = tpl.safe_substitute(
            connection_info=connection_info,
            max_threads=MAX_THREADS,
            share_dir=SHARE_DIR,
            ip_list=ip_list,
            delete_header='<th>操作</th>' if DELETE_ENABLED else '',
            file_rows=file_rows
        )
        
        return html.encode("utf-8")

    def _generate_simple_html(self, files, connection_info, ip_list, file_rows):
        """生成简单的HTML（当模板文件不存在时的备用方案）"""
        html = f"""
        <html>
        <head>
            <meta charset="UTF-8">
            <title>局域网文件共享</title>
            <style>
                body {{ font-family: Arial, sans-serif; max-width: 1000px; margin: 0 auto; padding: 20px; }}
                h1 {{ color: #2c3e50; }}
                .upload-form {{ margin: 20px 0; padding: 20px; background: #f8f9fa; border-radius: 8px; border: 1px solid #e9ecef; }}
                table {{ width: 100%; border-collapse: collapse; margin-top: 20px; }}
                th, td {{ padding: 12px; text-align: left; border-bottom: 1px solid #dee2e6; }}
                th {{ background-color: #e9ecef; font-weight: 600; }}
                a {{ color: #007bff; text-decoration: none; }}
                a:hover {{ text-decoration: underline; }}
                .status-panel {{ display: flex; gap: 20px; margin: 10px 0; padding: 15px; background: #e3f2fd; border-radius: 8px; }}
                .status-item {{ flex: 1; }}
                .status-title {{ font-weight: 600; color: #1565c0; margin-bottom: 5px; }}
                .status-value {{ color: #263238; }}
                .ip-list {{ max-height: 150px; overflow-y: auto; }}
                .delete-btn {{ padding: 2px 6px; background: #dc3545; color: white; border: none; border-radius: 3px; cursor: pointer; font-size: 12px; }}
                .delete-btn:hover {{ background: #c82333; }}
            </style>
        </head>
        <body>
            <h1>局域网文件共享</h1>
            <div class="status-panel">
                <div class="status-item">
                    <div class="status-title">当前并发连接数</div>
                    <div class="status-value">{connection_info}</div>
                </div>
                <div class="status-item">
                    <div class="status-title">最大支持并发数</div>
                    <div class="status-value">{MAX_THREADS}</div>
                </div>
                <div class="status-item">
                    <div class="status-title">共享目录</div>
                    <div class="status-value" style="word-break: break-all;">{SHARE_DIR}</div>
                </div>
            </div>
            <div class="status-panel">
                <div class="status-item">
                    <div class="status-title">已连接客户端IP</div>
                    <div class="status-value ip-list">{ip_list}</div>
                </div>
            </div>
            <div class="upload-form">
                <form id="uploadForm" method="post" enctype="multipart/form-data">
                    <input type="file" name="file" multiple style="padding: 5px;" onchange="checkFiles(this)">
                    <input type="hidden" name="overwrite" id="overwriteFlag" value="false">
                    <input type="submit" value="上传文件" style="padding: 6px 12px; background: #007bff; color: white; border: none; border-radius: 4px; cursor: pointer;">
                </form>
                <div id="fileConflictDialog" style="display: none; margin-top: 15px; padding: 15px; background: #fff3cd; border: 1px solid #ffeaa7; border-radius: 6px;">
                    <p><strong>⚠️ 文件冲突提示</strong></p>
                    <p id="conflictMessage"></p>
                    <div style="margin-top: 10px;">
                        <button onclick="confirmOverwrite()" style="padding: 5px 10px; background: #28a745; color: white; border: none; border-radius: 4px; cursor: pointer; margin-right: 10px;">覆盖文件</button>
                        <button onclick="cancelUpload()" style="padding: 5px 10px; background: #dc3545; color: white; border: none; border-radius: 4px; cursor: pointer;">取消上传</button>
                    </div>
                </div>
            </div>
            <script>
                let conflictFiles = [];
                
                function checkFiles(input) {{
                    const files = input.files;
                    const formData = new FormData();
                    for (let i = 0; i < files.length; i++) {{
                        formData.append('check_files', files[i].name);
                    }}
                    
                    fetch('/check-files', {{
                        method: 'POST',
                        body: formData
                    }})
                    .then(response => response.json())
                    .then(data => {{
                        if (data.conflicts && data.conflicts.length > 0) {{
                            conflictFiles = data.conflicts;
                            document.getElementById('conflictMessage').innerHTML = 
                                '以下文件已存在：<br>• ' + data.conflicts.join('<br>• ') + '<br><br>是否覆盖这些文件？';
                            document.getElementById('fileConflictDialog').style.display = 'block';
                        }} else {{
                            document.getElementById('fileConflictDialog').style.display = 'none';
                        }}
                    }})
                    .catch(error => {{
                        console.error('检查文件冲突失败:', error);
                    }});
                }}
                
                function confirmOverwrite() {{
                    document.getElementById('overwriteFlag').value = 'true';
                    document.getElementById('fileConflictDialog').style.display = 'none';
                    document.getElementById('uploadForm').submit();
                }}
                
                function cancelUpload() {{
                    document.getElementById('fileConflictDialog').style.display = 'none';
                    document.getElementById('uploadForm').reset();
                }}
                
                // 删除功能相关函数
                function confirmDelete(filename) {{
                    if (confirm('确定要删除文件 "' + filename + '" 吗？\\n\\n此操作不可恢复！')) {{
                        deleteFile(filename);
                    }}
                }}
                
                function deleteFile(filename) {{
                    fetch('/delete/' + encodeURIComponent(filename), {{
                        method: 'DELETE'
                    }})
                    .then(response => response.json())
                    .then(data => {{
                        if (data.success) {{
                            alert('文件 "' + filename + '" 删除成功！');
                            location.reload(); // 刷新页面
                        }} else {{
                            alert('删除失败：' + data.message);
                        }}
                    }})
                    .catch(error => {{
                        console.error('删除文件失败:', error);
                        alert('删除文件时发生错误');
                    }});
                }}
            </script>
            <table>
                <tr><th>名称</th><th>类型</th><th>大小</th><th>修改时间</th>{'<th>操作</th>' if DELETE_ENABLED else ''}</tr>
                {file_rows}
            </table>
        </body>
        </html>
        """
        return html.encode("utf-8")

    def _check_file_conflicts(self, file_names):
        """检查文件冲突"""
        conflicts = []
        for file_name in file_names:
            safe_name = self._sanitize_filename(file_name)
            if not safe_name:
                continue
            if os.path.exists(os.path.join(SHARE_DIR, safe_name)):
                conflicts.append(safe_name)
        return conflicts

    def _sanitize_filename(self, raw_name):
        raw_name = (raw_name or "").strip()
        if not raw_name:
            return ""
        raw_name = raw_name.replace("\\", "/")
        safe_name = os.path.basename(raw_name)
        if safe_name in ("", ".", ".."):
            return ""
        return safe_name

    def do_GET(self):
        """处理GET请求（新增连接状态更新）"""
        # 增加连接数
        self._update_connection_status(is_increment=True)
        try:
            with thread_semaphore:
                parsed_url = urllib.parse.urlparse(self.path)
                path = urllib.parse.unquote(parsed_url.path)
                params = urllib.parse.parse_qs(parsed_url.query)
                
                # 检查是否是管理员命令
                if path.startswith('/admin'):
                    # 设备/IP 白名单校验（仅当设置了白名单时生效）
                    client_ip = self._get_client_ip()
                    if ADMIN_ALLOWED_IPS and client_ip not in ADMIN_ALLOWED_IPS:
                        self._send_response(403, content="禁止访问：当前设备未被授权执行管理员命令".encode("utf-8"))
                        return
                    if verify_admin_secret(path, params):
                        success, message = handle_admin_command(path, params)
                        if success:
                            self._send_response(200, content=f"<html><body><h1>管理员操作成功</h1><p>{message}</p><br><a href='/'>返回主页</a></body></html>".encode("utf-8"))
                        else:
                            self._send_response(400, content=f"<html><body><h1>操作失败</h1><p>{message}</p><br><a href='/'>返回主页</a></body></html>".encode("utf-8"))
                    else:
                        self._send_response(403, content="禁止访问：无效的管理员密钥".encode("utf-8"))
                    return
                
                # 检查文件冲突（AJAX请求）
                if path == '/check-files':
                    # 这个请求会在do_POST中处理
                    self._send_response(404, content="请使用POST方法检查文件冲突".encode("utf-8"))
                    return

                # 状态接口（供前端定时刷新）
                if path == '/api/status':
                    ip_list = "<br>".join(sorted(client_ips)) if client_ips else "暂无连接"
                    connection_info = f"{current_connections}/{MAX_THREADS}"
                    payload = json.dumps(
                        {"connection_info": connection_info, "ip_list": ip_list},
                        ensure_ascii=False
                    ).encode("utf-8")
                    self._send_response(
                        200,
                        content_type="application/json; charset=utf-8",
                        content=payload
                    )
                    return
                
                # 处理普通文件请求
                file_path = os.path.join(SHARE_DIR, path.lstrip("/"))

                # 路径安全校验（防止目录遍历）
                if not os.path.abspath(file_path).startswith(os.path.abspath(SHARE_DIR)):
                    self._send_response(403, content="禁止访问：非法路径".encode("utf-8"))
                    return

                if os.path.isdir(file_path):
                    self._send_response(200, content=self._list_files())
                elif os.path.isfile(file_path):
                    # 检查下载权限
                    filename = os.path.basename(file_path)
                    
                    # 如果全局下载被禁用，或者文件在禁止列表中
                    if DOWNLOAD_DISABLED or filename in FORBIDDEN_FILES:
                        # 美化下载禁止界面
                        forbidden_html = f"""
                        <html>
                        <head>
                            <meta charset="UTF-8">
                            <title>下载被禁止</title>
                            <style>
                                body {{
                                    font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
                                    background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
                                    margin: 0;
                                    padding: 0;
                                    min-height: 100vh;
                                    display: flex;
                                    align-items: center;
                                    justify-content: center;
                                }}
                                .modal {{
                                    background: white;
                                    border-radius: 15px;
                                    box-shadow: 0 20px 40px rgba(0,0,0,0.1);
                                    padding: 40px;
                                    text-align: center;
                                    max-width: 400px;
                                    animation: slideIn 0.3s ease-out;
                                }}
                                @keyframes slideIn {{
                                    from {{
                                        opacity: 0;
                                        transform: translateY(-50px);
                                    }}
                                    to {{
                                        opacity: 1;
                                        transform: translateY(0);
                                    }}
                                }}
                                .icon {{
                                    font-size: 60px;
                                    color: #e74c3c;
                                    margin-bottom: 20px;
                                }}
                                h1 {{
                                    color: #2c3e50;
                                    margin-bottom: 15px;
                                    font-size: 24px;
                                    font-weight: 600;
                                }}
                                p {{
                                    color: #7f8c8d;
                                    margin-bottom: 25px;
                                    line-height: 1.6;
                                    font-size: 16px;
                                }}
                                .filename {{
                                    background: #f8f9fa;
                                    padding: 8px 12px;
                                    border-radius: 6px;
                                    font-family: 'Courier New', monospace;
                                    color: #e74c3c;
                                    font-weight: bold;
                                    display: inline-block;
                                    margin: 10px 0;
                                }}
                                .button {{
                                    background: linear-gradient(45deg, #3498db, #2980b9);
                                    color: white;
                                    padding: 12px 25px;
                                    border: none;
                                    border-radius: 25px;
                                    text-decoration: none;
                                    display: inline-block;
                                    font-weight: 500;
                                    transition: all 0.3s ease;
                                    cursor: pointer;
                                    font-size: 14px;
                                }}
                                .button:hover {{
                                    transform: translateY(-2px);
                                    box-shadow: 0 5px 15px rgba(52, 152, 219, 0.4);
                                }}
                                .reason {{
                                    background: #fff5f5;
                                    border-left: 4px solid #e74c3c;
                                    padding: 15px;
                                    margin: 20px 0;
                                    border-radius: 0 8px 8px 0;
                                    text-align: left;
                                }}
                            </style>
                        </head>
                        <body>
                            <div class="modal">
                                <div class="icon">🚫</div>
                                <h1>下载被禁止</h1>
                                <p>抱歉，您请求的文件无法下载</p>
                                <div class="filename">{filename}</div>
                                <div class="reason">
                                    <strong>原因：</strong>
                                    {"全局下载功能已被管理员禁用" if DOWNLOAD_DISABLED else "此文件已被管理员列入禁止下载列表"}
                                </div>
                                <a href="/" class="button">返回主页</a>
                            </div>
                        </body>
                        </html>
                        """
                        self._send_response(403, content=forbidden_html.encode("utf-8"))
                        return
                    # 大文件分块下载（避免一次性加载到内存）
                    try:
                        file_size = os.path.getsize(file_path)
                        self.send_response(200)
                        self.send_header("Content-Type", "application/octet-stream")
                        self.send_header("Content-Disposition",
                                         f"attachment; filename*=UTF-8''{urllib.parse.quote(os.path.basename(file_path))}")
                        self.send_header("Content-Length", str(file_size))
                        self.end_headers()

                        # 分块读取文件并发送
                        with open(file_path, "rb") as f:
                            while chunk := f.read(CHUNK_SIZE):
                                self.wfile.write(chunk)
                                self.wfile.flush()  # 强制刷新缓冲区
                    except Exception as e:
                        self._send_response(500, content=f"下载失败：{str(e)}".encode("utf-8"))
                else:
                    self._send_response(404, content="文件/文件夹不存在".encode("utf-8"))
        except Exception as e:
            # 捕获所有未预期的异常，避免服务崩溃
            self._send_response(500, content=f"请求处理失败：{str(e)}".encode("utf-8"))
        finally:
            # 无论请求是否成功，都减少连接数
            self._update_connection_status(is_increment=False)

    def do_DELETE(self):
        """处理DELETE请求 - 文件删除功能"""
        # 增加连接数
        self._update_connection_status(is_increment=True)
        try:
            with thread_semaphore:
                path = urllib.parse.unquote(self.path)
                
                # 检查删除功能是否启用
                if not DELETE_ENABLED:
                    self._send_response(403, content=json.dumps({'success': False, 'message': '文件删除功能已禁用'}).encode('utf-8'), content_type='application/json')
                    return
                
                # 解析删除路径 - 格式: /delete/文件名
                if path.startswith('/delete/'):
                    filename = path[8:]  # 移除 '/delete/' 前缀
                    file_path = os.path.join(SHARE_DIR, filename)
                    
                    # 路径安全校验（防止目录遍历）
                    if not os.path.abspath(file_path).startswith(os.path.abspath(SHARE_DIR)):
                        self._send_response(403, content=json.dumps({'success': False, 'message': '非法路径'}).encode('utf-8'), content_type='application/json')
                        return
                    
                    # 检查文件是否存在
                    if not os.path.exists(file_path):
                        self._send_response(404, content=json.dumps({'success': False, 'message': '文件不存在'}).encode('utf-8'), content_type='application/json')
                        return
                    
                    # 检查是否为文件（不能删除目录）
                    if os.path.isdir(file_path):
                        self._send_response(400, content=json.dumps({'success': False, 'message': '不能删除目录'}).encode('utf-8'), content_type='application/json')
                        return
                    
                    try:
                        # 执行删除操作
                        os.remove(file_path)
                        log_admin_action("删除文件", f"文件 {filename} 已被删除")
                        self._send_response(200, content=json.dumps({'success': True, 'message': f'文件 {filename} 删除成功'}).encode('utf-8'), content_type='application/json')
                    except Exception as e:
                        self._send_response(500, content=json.dumps({'success': False, 'message': f'删除失败：{str(e)}'}).encode('utf-8'), content_type='application/json')
                else:
                    self._send_response(400, content=json.dumps({'success': False, 'message': '无效的删除请求'}).encode('utf-8'), content_type='application/json')
        except Exception as e:
            # 捕获所有未预期的异常，避免服务崩溃
            self._send_response(500, content=json.dumps({'success': False, 'message': f'请求处理失败：{str(e)}'}).encode('utf-8'), content_type='application/json')
        finally:
            # 无论请求是否成功，都减少连接数
            self._update_connection_status(is_increment=False)

    def do_POST(self):
        """处理POST请求（新增连接状态更新）"""
        # 增加连接数
        self._update_connection_status(is_increment=True)
        try:
            with thread_semaphore:
                path = urllib.parse.unquote(self.path)
                
                # 处理文件冲突检查请求
                if path == '/check-files':
                    content_length = int(self.headers.get("Content-Length", 0))
                    post_data = self.rfile.read(content_length).decode('utf-8')
                    
                    # 解析文件名
                    parsed_data = urllib.parse.parse_qs(post_data)
                    file_names = parsed_data.get('check_files', [])
                    
                    # 检查冲突
                    conflicts = self._check_file_conflicts(file_names)
                    
                    # 返回JSON响应
                    response_data = json.dumps({'conflicts': conflicts})
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.send_header('Access-Control-Allow-Origin', '*')
                    self.end_headers()
                    self.wfile.write(response_data.encode('utf-8'))
                    return
                
                content_type = self.headers.get("Content-Type", "")
                if not content_type.startswith("multipart/form-data"):
                    self._send_response(400, content="不支持的请求类型：仅支持文件上传".encode("utf-8"))
                    return

                try:
                    content_length = int(self.headers.get("Content-Length", 0))
                    if "boundary=" not in content_type:
                        self._send_response(400, content="上传失败：缺少 boundary".encode("utf-8"))
                        return
                    boundary = content_type.split("boundary=")[1].encode()
                    # 分块读取请求体（避免大文件一次性加载到内存）
                    data = BytesIO()
                    remaining = content_length
                    while remaining > 0:
                        chunk = self.rfile.read(min(remaining, CHUNK_SIZE))
                        if not chunk:
                            break
                        data.write(chunk)
                        remaining -= len(chunk)
                    data.seek(0)
                    full_data = data.read()

                    # 解析上传的文件
                    parts = full_data.split(boundary)[1:-1]
                    overwrite = False
                    
                    # 检查是否有覆盖标志
                    for part in parts:
                        part = part.strip()
                        if not part:
                            continue
                        headers_end = part.find(b"\r\n\r\n")
                        if headers_end == -1:
                            continue
                        headers = part[:headers_end].decode("utf-8", errors="ignore")
                        
                        # 检查是否是overwrite字段
                        if 'name="overwrite"' in headers:
                            overwrite_value = part[headers_end + 4:].strip().decode("utf-8")
                            overwrite = overwrite_value.lower() == "true"
                            break

                    for part in parts:
                        part = part.strip()
                        if not part:
                            continue

                        headers_end = part.find(b"\r\n\r\n")
                        if headers_end == -1:
                            continue
                        headers = part[:headers_end].decode("utf-8", errors="ignore")
                        file_name = None

                        # 提取文件名
                        for line in headers.split("\r\n"):
                            if "filename=" in line:
                                file_name = line.split("filename=")[1].strip('"').strip()
                                break

                        if file_name and file_name != "undefined" and 'name="file"' in headers:
                            file_content = part[headers_end + 4:]
                            safe_name = self._sanitize_filename(file_name)
                            if not safe_name:
                                continue
                            save_path = os.path.join(SHARE_DIR, safe_name)
                            if not os.path.abspath(save_path).startswith(os.path.abspath(SHARE_DIR)):
                                continue
                            
                            # 如果文件已存在且不允许覆盖，则跳过
                            if os.path.exists(save_path) and not overwrite:
                                continue
                                
                            # 分块写入文件
                            with open(save_path, "wb") as f:
                                f.write(file_content)

                    # 上传完成后重定向
                    self.send_response(302)
                    self.send_header("Location", "/")
                    self.end_headers()
                except Exception as e:
                    self._send_response(500, content=f"上传失败：{str(e)}".encode("utf-8"))
        except Exception as e:
            # 捕获所有未预期的异常，避免服务崩溃
            self._send_response(500, content=f"请求处理失败：{str(e)}".encode("utf-8"))
        finally:
            # 无论请求是否成功，都减少连接数
            self._update_connection_status(is_increment=False)


def run_server():
    """启动多线程文件共享服务器"""
    ip = get_local_ip()
    # 默认总是将当前启动服务的设备（本机IP）以及 127.0.0.1 加入管理员命令白名单（即使已设置了其他白名单）
    ADMIN_ALLOWED_IPS.add(ip)
    ADMIN_ALLOWED_IPS.add("127.0.0.1")
    server_address = (ip, PORT)
    try:
        httpd = ThreadedHTTPServer(server_address, FileShareHandler)
        print("=" * 60)
        print("局域网文件共享服务（并发监控版）已启动")
        print(f"共享文件夹：{SHARE_DIR}")
        print(f"访问地址：http://{ip}:{PORT}")
        print(f"最大并发数：{MAX_THREADS} | 请求超时：{REQUEST_TIMEOUT}秒")
        print("=" * 60)
        print("🔒 下载控制功能已启用")
        print(f"管理员密钥：{ADMIN_SECRET}")
        print(f"管理员日志：{ADMIN_LOG_FILE}")
        print("管理员命令示例：")
        print(f"  访问地址： http://{ip}:{PORT}")
        print("\n管理员命令示例：")
        print(f"  禁用下载：http://{ip}:{PORT}/admin?secret={ADMIN_SECRET}&cmd=disable_download")
        print(f"  启用下载：http://{ip}:{PORT}/admin?secret={ADMIN_SECRET}&cmd=enable_download")
        print(f"  禁止文件：http://{ip}:{PORT}/admin?secret={ADMIN_SECRET}&cmd=forbid_file&file=文件名")
        print(f"  允许文件：http://{ip}:{PORT}/admin?secret={ADMIN_SECRET}&cmd=allow_file&file=文件名")
        print(f"  启用删除：http://{ip}:{PORT}/admin?secret={ADMIN_SECRET}&cmd=enable_delete")
        print(f"  禁用删除：http://{ip}:{PORT}/admin?secret={ADMIN_SECRET}&cmd=disable_delete")
        print(f"  查看状态：http://{ip}:{PORT}/admin?secret={ADMIN_SECRET}&cmd=list_forbidden")
        if ADMIN_ALLOWED_IPS:
            print(f"\n管理员命令允许的设备IP：{', '.join(ADMIN_ALLOWED_IPS)}")
        print(f"信任反向代理：{'是' if ADMIN_TRUST_PROXY else '否'}")
        print("=" * 60)
        print("控制台将实时监控连接状态，按 Ctrl+C 停止服务")
        print("=" * 60)
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n服务正在停止...")
        httpd.server_close()
        print(f"服务已停止，累计连接的客户端IP：{sorted(client_ips)}")
    except OSError as e:
        if "address already in use" in str(e).lower():
            print(f"错误：端口{PORT}已被占用，请更换端口后重试")
        else:
            print(f"启动失败：{str(e)}")


if __name__ == "__main__":
    run_server()
