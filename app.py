import os
import sys
import subprocess
import threading
import time
import zipfile
import shutil
import psutil
from functools import wraps
from flask import Flask, render_template, request, jsonify, session, redirect, url_for
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "pycloud_super_secret_key_2026")

# كلمة مرور الدخول للوحة التحكم (يمكنك تغييرها من هنا أو من متغيرات البيئة)
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "admin123")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
WORKSPACE = os.path.join(BASE_DIR, "workspace")
os.makedirs(WORKSPACE, exist_ok=True)

processes = {}
logs = {}

def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get("logged_in"):
            if request.path.startswith("/api/"):
                return jsonify({"status": "unauthorized", "message": "غير مصرح"}), 401
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return decorated

def stream_output(process_id, proc):
    logs[process_id] = []
    try:
        for line in iter(proc.stdout.readline, ''):
            if line:
                logs[process_id].append(line.rstrip())
                if len(logs[process_id]) > 300:
                    logs[process_id].pop(0)
    except Exception as e:
        logs[process_id].append(f"[ERROR] {str(e)}")
    finally:
        if proc.stdout:
            proc.stdout.close()
        code = proc.poll()
        logs[process_id].append(f"[SYSTEM] انتهت العملية (Exit Code: {code})")

@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        pwd = request.form.get("password", "")
        if pwd == ADMIN_PASSWORD:
            session["logged_in"] = True
            return redirect(url_for("index"))
        else:
            error = "كلمة المرور غير صحيحة!"
    return render_template("login.html", error=error)

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))

@app.route("/")
@login_required
def index():
    return render_template("index.html")

@app.route("/api/stats", methods=["GET"])
@login_required
def system_stats():
    cpu = psutil.cpu_percent(interval=0.1)
    ram = psutil.virtual_memory().percent
    disk = psutil.disk_usage(BASE_DIR).percent
    active = sum(1 for p in processes.values() if p.poll() is None)
    return jsonify({
        "cpu": cpu,
        "ram": ram,
        "disk": disk,
        "active_bots": active,
        "python_ver": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    })

@app.route("/api/files", methods=["GET"])
@login_required
def list_files():
    files_info = []
    for fname in sorted(os.listdir(WORKSPACE)):
        fpath = os.path.join(WORKSPACE, fname)
        if os.path.isfile(fpath):
            running = fname in processes and processes[fname].poll() is None
            size_kb = round(os.path.getsize(fpath) / 1024, 2)
            files_info.append({
                "name": fname,
                "size": f"{size_kb} KB",
                "running": running
            })
    return jsonify({"files": files_info})

@app.route("/api/file/read", methods=["POST"])
@login_required
def read_file():
    fname = secure_filename(request.json.get("filename", ""))
    fpath = os.path.join(WORKSPACE, fname)
    if not os.path.isfile(fpath):
        return jsonify({"status": "error", "message": "الملف غير موجود"})
    try:
        with open(fpath, "r", encoding="utf-8") as f:
            content = f.read()
        return jsonify({"status": "success", "content": content, "filename": fname})
    except Exception as e:
        return jsonify({"status": "error", "message": f"لا يمكن قراءة الملف كنص: {str(e)}"})

@app.route("/api/file/delete", methods=["POST"])
@login_required
def delete_file():
    fname = secure_filename(request.json.get("filename", ""))
    fpath = os.path.join(WORKSPACE, fname)
    if fname in processes and processes[fname].poll() is None:
        processes[fname].terminate()
    if os.path.isfile(fpath):
        os.remove(fpath)
        return jsonify({"status": "success", "message": "تم حذف الملف"})
    return jsonify({"status": "error", "message": "الملف غير موجود"})

@app.route("/api/upload", methods=["POST"])
@login_required
def upload_file():
    if "file" not in request.files:
        return jsonify({"status": "error", "message": "لم يتم اختيار ملف"})
    file = request.files["file"]
    if not file.filename:
        return jsonify({"status": "error", "message": "اسم الملف فارغ"})
    
    fname = secure_filename(file.filename)
    save_path = os.path.join(WORKSPACE, fname)
    file.save(save_path)

    # فك الضغط تلقائياً إذا كان ملف zip
    if fname.lower().endswith(".zip"):
        try:
            with zipfile.ZipFile(save_path, 'r') as zf:
                zf.extractall(WORKSPACE)
            os.remove(save_path)
            return jsonify({"status": "success", "message": f"تم رفع وفك ضغط {fname} بنجاح!"})
        except Exception as e:
            return jsonify({"status": "error", "message": f"خطأ في فك الضغط: {str(e)}"})

    return jsonify({"status": "success", "message": f"تم رفع {fname} بنجاح!"})

@app.route("/api/install", methods=["POST"])
@login_required
def install_package():
    data = request.json
    package = data.get("package", "").strip()
    if not package:
        return jsonify({"status": "error", "output": "يرجى إدخال اسم المكتبة."})
    
    if any(char in package for char in [';', '&', '|', '$', '`', '>', '<']):
        return jsonify({"status": "error", "output": "أحرف غير مسموح بها."})

    try:
        cmd = [sys.executable, "-m", "pip", "install"] + package.split()
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=180
        )
        output = (result.stdout + "
" + result.stderr).strip()
        return jsonify({"status": "success", "output": output or "تم التثبيت بنجاح."})
    except subprocess.TimeoutExpired:
        return jsonify({"status": "error", "output": "انتهت مهلة التثبيت (Timeout)."})
    except Exception as e:
        return jsonify({"status": "error", "output": str(e)})

@app.route("/api/install_requirements", methods=["POST"])
@login_required
def install_requirements():
    req_path = os.path.join(WORKSPACE, "requirements.txt")
    if not os.path.isfile(req_path):
        return jsonify({"status": "error", "output": "ملف requirements.txt غير موجود داخل مجلد المشاريع."})
    try:
        result = subprocess.run(
            [sys.executable, "-m", "pip", "install", "-r", req_path],
            capture_output=True,
            text=True,
            timeout=240
        )
        output = (result.stdout + "
" + result.stderr).strip()
        return jsonify({"status": "success", "output": output or "تم تثبيت جميع المكاتب من requirements.txt"})
    except Exception as e:
        return jsonify({"status": "error", "output": str(e)})

@app.route("/api/run", methods=["POST"])
@login_required
def run_script():
    data = request.json
    filename = secure_filename(data.get("filename", "main.py").strip())
    code = data.get("code", "")
    
    if not filename:
        filename = "main.py"
    if not filename.endswith(".py"):
        filename += ".py"
        
    filepath = os.path.join(WORKSPACE, filename)
    with open(filepath, "w", encoding="utf-8") as f:
        f.write(code)
        
    if filename in processes and processes[filename].poll() is None:
        processes[filename].terminate()
        try:
            processes[filename].wait(timeout=2)
        except Exception:
            processes[filename].kill()

    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"

    proc = subprocess.Popen(
        [sys.executable, "-u", filepath],
        cwd=WORKSPACE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        env=env
    )
    processes[filename] = proc
    threading.Thread(target=stream_output, args=(filename, proc), daemon=True).start()
    
    return jsonify({"status": "running", "message": f"تم تشغيل {filename} بنجاح!"})

@app.route("/api/stop", methods=["POST"])
@login_required
def stop_script():
    filename = secure_filename(request.json.get("filename", "main.py"))
    if filename in processes and processes[filename].poll() is None:
        processes[filename].terminate()
        logs.setdefault(filename, []).append("[SYSTEM] تم إيقاف السكريبت يدوياً.")
        return jsonify({"status": "stopped", "message": "تم الإيقاف."})
    return jsonify({"status": "error", "message": "السكريبت متوقف بالفعل."})

@app.route("/api/logs/<filename>", methods=["GET"])
@login_required
def get_logs(filename):
    filename = secure_filename(filename)
    is_running = filename in processes and processes[filename].poll() is None
    return jsonify({
        "logs": logs.get(filename, ["جاهز للتشغيل..."]),
        "running": is_running
    })

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)
