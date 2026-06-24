# 局域网文件共享系统

一个功能强大、安全可靠的局域网文件共享解决方案，支持并发访问控制和文件下载权限管理。

## 🌟 主要特性

### 核心功能
- **多线程并发处理** - 支持最多50个并发连接
- **实时连接监控** - 显示当前连接数和客户端IP
- **文件上传下载** - 支持大文件分块传输
- **Web界面管理** - 简洁直观的浏览器界面

### 安全特性
- **下载权限控制** - 管理员可控制文件下载权限
- **隐藏管理接口** - 安全的后台管理功能
- **路径安全校验** - 防止目录遍历攻击
- **操作日志记录** - 完整的系统操作记录

## 🚀 快速开始

### 环境要求
- Python 3.9+
- 基础版（[lan_share.py](./lan_share.py)）仅使用标准库，可直接运行
- 可选依赖：
  - 运行测试脚本需要 `requests`
  - 运行 Flask 版服务端（[server.py](./server.py)）需要 `flask`

### 启动服务
```bash
python lan_share.py
```

服务启动后会显示：
- 共享文件夹路径
- 访问地址（如：http://192.168.1.100:8000）
- 管理员密钥（用于下载权限控制）
- 最大并发连接数

### 访问共享
在局域网内的其他设备上，打开浏览器访问显示的地址即可使用文件共享功能。

## 📋 操作命令

### 基本使用
1. **文件浏览** - 访问主页查看共享文件列表
2. **文件下载** - 点击文件名即可下载
3. **文件上传** - 使用页面上传表单上传文件
4. **状态监控** - 实时查看连接状态和客户端信息

### 下载权限管理
系统提供安全的下载控制功能，管理员可以通过特殊URL控制文件下载权限。

#### 管理命令格式
```
http://服务器地址:端口/admin?secret=管理员密钥&cmd=命令&参数=值
```

#### 可用管理命令

| 命令 | 参数 | 说明 | 示例 |
|------|------|------|------|
| `disable_download` | 无 | 禁用所有文件下载 | `/admin?secret=密钥&cmd=disable_download` |
| `enable_download` | 无 | 启用所有文件下载 | `/admin?secret=密钥&cmd=enable_download` |
| `forbid_file` | `file` | 禁止特定文件下载 | `/admin?secret=密钥&cmd=forbid_file&file=文档.pdf` |
| `allow_file` | `file` | 允许特定文件下载 | `/admin?secret=密钥&cmd=allow_file&file=文档.pdf` |
| `list_forbidden` | 无 | 查看当前状态 | `/admin?secret=密钥&cmd=list_forbidden` |

#### 管理示例
假设管理员密钥为 `abc123def456`，服务器地址为 `192.168.1.100`：

1. **禁止敏感文件下载**
```
http://192.168.1.100:8000/admin?secret=abc123def456&cmd=forbid_file&file=机密文档.xlsx
```

2. **临时禁用所有下载**
```
http://192.168.1.100:8000/admin?secret=abc123def456&cmd=disable_download
```

3. **查看当前状态**
```
http://192.168.1.100:8000/admin?secret=abc123def456&cmd=list_forbidden
```

## 🔧 配置参数

### 可修改的配置
在 `lan_share.py` 文件开头可以修改以下参数：

```python
SHARE_DIR = os.path.join(os.path.expanduser("~"), "LanShare")  # 共享文件夹路径
PORT = 8000  # 服务端口
MAX_THREADS = 50  # 最大并发线程数
REQUEST_TIMEOUT = 30  # 请求超时时间（秒）
CHUNK_SIZE = 1024 * 1024  # 大文件分块大小（1MB）
```

### 默认共享目录
- Windows: `C:\Users\用户名\LanShare`
- macOS/Linux: `~/LanShare`

## 📁 文件结构

```
lan-share/
├── lan_share.py              # 主程序文件
├── server.py                 # Flask版本（可选）
├── templates/
│   └── index.html            # Web界面模板
├── test_download_control.py  # 下载控制测试脚本
├── 下载控制说明.md          # 详细使用说明
├── README.md                 # 本文件
└── 局域网文件共享.spec # 并发版打包配置
```

## 🛡️ 安全说明

### 下载控制安全
- 管理员密钥每次启动时随机生成
- 管理接口完全隐藏，普通用户无法发现
- 所有管理操作都有详细日志记录
- 文件名精确匹配，防止误操作

### 系统安全
- 路径严格校验，防止目录遍历
- 并发连接数限制，防止资源耗尽
- 请求超时机制，避免连接挂起
- 异常捕获处理，确保服务稳定

## 🧪 测试

### 下载控制测试
运行测试脚本验证下载控制功能：
```bash
pip install -r requirements.txt
python test_download_control.py
```

## 🧩 Flask 版本（可选）

如果你希望使用 Flask 实现的 Web UI / API（支持 token 访问控制），可以使用 [server.py](./server.py)：

```bash
pip install -r requirements.txt
python server.py --root "共享目录路径" --host 0.0.0.0 --port 9000
```

可选参数：

- `--token`：开启访问口令校验（前端会提示输入 token）

示例：

```bash
python server.py --root "%USERPROFILE%\LanShare" --port 9000 --token "your-token"
```

### 功能测试
1. 启动服务后，从其他设备访问
2. 测试文件上传和下载
3. 测试并发访问（可开启多个浏览器标签）
4. 测试下载权限控制功能

## 📊 性能参数

- **最大并发连接**: 50个（可配置）
- **文件传输块大小**: 1MB
- **请求超时时间**: 30秒
- **支持文件大小**: 无限制（分块传输）

## 📦 打包发布

### 安装打包工具
```bash
pip install pyinstaller
```

### 打包命令
```bash
# 基础版本打包
pyinstaller -F -w -i icon.ico --clean --name "局域网文件共享" lan_share.py

# 并发版本打包（推荐）
pyinstaller -F  --clean --name "局域网文件共享" lan_share.py

# 快速打包（使用现有spec文件）
pyinstaller 局域网文件共享.spec
pyinstaller 局域网文件共享_并发版.spec
```

### 打包参数说明
- `-F`: 打包成单个可执行文件
- `-w`: 不显示命令行窗口（Windows）
- `-i icon.ico`: 设置程序图标（可选）
- `--clean`: 清理临时文件
- `--name`: 设置输出文件名
- `--onefile`: 同 `-F`，打包成单个文件
- `--windowed`: 同 `-w`，窗口模式
- `--noconsole`: 不显示控制台（Windows）

### 打包后文件
打包完成后，可执行文件会在 `dist` 目录中：
- `dist/局域网文件共享.exe` - 基础版本
- `dist/局域网文件共享_并发版.exe` - 并发版本

### 使用打包版本
1. 运行打包后的exe文件
2. 程序会在后台启动服务
3. 在浏览器中访问显示的地址
4. 使用下载控制功能（查看控制台获取管理员密钥）

### 注意事项
- 打包版本默认不显示控制台，请查看日志文件获取管理员密钥
- 管理员日志文件位置：`用户目录\LanShare\.admin.log`
- 建议创建快捷方式方便使用

### 自定义打包配置
如果已有的 `.spec` 文件不满足需求，可以自定义打包配置：
```bash
# 生成spec文件（自定义配置）
pyinstaller --name "我的文件共享" --onefile --windowed --icon=myicon.ico lan_share.py

# 编辑生成的spec文件进行高级配置
# 然后使用spec文件打包
pyinstaller 我的文件共享.spec
```

## 🔍 故障排除

### 常见问题

1. **端口被占用**
   - 修改 `PORT` 参数使用其他端口
   - 或关闭占用该端口的程序

2. **无法访问**
   - 检查防火墙设置
   - 确认IP地址正确
   - 验证网络连接

3. **权限问题**
   - 确保对共享目录有读写权限
   - 以管理员身份运行程序

4. **下载控制无效**
   - 检查管理员密钥是否正确
   - 确认文件名准确无误
   - 查看管理员日志了解操作记录

### 日志文件
- **管理员操作日志**: `~\LanShare\.admin.log`
- **程序运行日志**: 控制台输出

## 📞 支持

如有问题，请检查以下内容：
1. 确认Python版本符合要求
2. 检查网络连接和防火墙设置
3. 查看控制台输出和日志文件
4. 运行测试脚本验证功能

## 📄 许可证

本项目使用 MIT License，详见 [LICENSE](./LICENSE)。

---

**注意**: 本系统适用于局域网环境，请勿在公网直接使用。如需公网访问，请配置适当的网络安全措施。
