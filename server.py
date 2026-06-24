import os
import argparse
from flask import Flask, request, send_file, jsonify, abort, render_template

app = Flask(__name__, template_folder="templates")

SHARE_ROOT = ""
AUTH_TOKEN = ""


def safe_join(root, rel_path):
    # 防止 .. 越权
    rel_path = rel_path.replace("\\", "/")
    rel_path = os.path.normpath(rel_path)
    if rel_path.startswith(".."):
        abort(400, description="Invalid path")
    return os.path.join(root, rel_path)


def check_auth():
    # 如果没设置 token，则不检查
    if not AUTH_TOKEN:
        return
    # 优先从 Header 中取，其次从 URL ?token= 取（为了方便浏览器下载）
    token = request.headers.get("X-Auth-Token") or request.args.get("token", "")
    if token != AUTH_TOKEN:
        abort(401, description="Unauthorized")


@app.route("/")
def index_page():
    # 把是否启用 token 告诉前端（仅用于 UI）
    return render_template("index.html", need_token=bool(AUTH_TOKEN))


@app.route("/api/list", methods=["GET"])
def list_dir():
    check_auth()
    rel_path = request.args.get("path", "").strip()
    abs_path = safe_join(SHARE_ROOT, rel_path)

    if not os.path.exists(abs_path):
        abort(404, description="Path not found")
    if not os.path.isdir(abs_path):
        abort(400, description="Not a directory")

    items = []
    for name in os.listdir(abs_path):
        full = os.path.join(abs_path, name)
        items.append({
            "name": name,
            "is_dir": os.path.isdir(full),
            "size": os.path.getsize(full) if os.path.isfile(full) else 0
        })

    items.sort(key=lambda x: (not x["is_dir"], x["name"].lower()))

    return jsonify({
        "ok": True,
        "current_path": rel_path,
        "items": items
    })


@app.route("/api/download", methods=["GET"])
def download():
    check_auth()
    rel_path = request.args.get("path", "").strip()
    abs_path = safe_join(SHARE_ROOT, rel_path)

    if not os.path.exists(abs_path) or not os.path.isfile(abs_path):
        abort(404, description="File not found")

    return send_file(abs_path, as_attachment=True)


@app.route("/api/upload", methods=["POST"])
def upload():
    check_auth()
    rel_dir = request.args.get("path", "").strip()
    abs_dir = safe_join(SHARE_ROOT, rel_dir)

    if not os.path.exists(abs_dir):
        os.makedirs(abs_dir, exist_ok=True)

    if "file" not in request.files:
        abort(400, description="No file part")

    f = request.files["file"]
    if f.filename == "":
        abort(400, description="No selected file")

    # 简单防护：去掉路径等特殊字符
    filename = os.path.basename(f.filename)
    save_path = os.path.join(abs_dir, filename)
    f.save(save_path)

    return jsonify({"ok": True, "message": "uploaded", "filename": filename})


def main():
    global SHARE_ROOT, AUTH_TOKEN

    parser = argparse.ArgumentParser(description="LAN File Share Web Server")
    parser.add_argument("--root", required=True, help="Shared root directory")
    parser.add_argument("--host", default="0.0.0.0", help="Listen host")
    parser.add_argument("--port", type=int, default=9000, help="Listen port")
    parser.add_argument("--token", default="", help="Auth token (optional)")
    args = parser.parse_args()

    SHARE_ROOT = os.path.abspath(args.root)
    AUTH_TOKEN = args.token

    print(f"Share root: {SHARE_ROOT}")
    print(f"Auth token: {AUTH_TOKEN or '(none)'}")
    print(f"Listening on {args.host}:{args.port}")
    app.run(host=args.host, port=args.port, debug=False)


if __name__ == "__main__":
    main()
