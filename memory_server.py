# memory_server.py
from fastapi import FastAPI, Query, HTTPException, UploadFile, File
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware

import os
import time
import json
import threading
import shutil
import hashlib

app = FastAPI(title="Cold-State Memory Server", version="2.4")

# =========================
# ✅ CORS — REQUIRED FOR PORTAL
# =========================

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# =========================
# CONFIG
# =========================

BASE_DIR = r"C:\Users\hp\Desktop"
SNAPSHOT_FILE = "memory_snapshot.json"

REFRESH_INTERVAL = 60
SNAPSHOT_INTERVAL = 120

INDEX = {}
INDEX_LOCK = threading.Lock()

# =========================
# HASH
# =========================

def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()

# =========================

def unique_name(path):
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    i = 1
    while True:
        newp = f"{base}_{i}{ext}"
        if not os.path.exists(newp):
            return newp
        i += 1

# =========================
# ✅ INDEX BUILD — NOW FILES + FOLDERS
# =========================

def build_index():
    new_index = {}

    for root, dirs, files in os.walk(BASE_DIR):

        # ---- FOLDERS ----
        for d in dirs:
            full = os.path.join(root, d)
            try:
                new_index[d.lower()] = {
                    "filename": d,
                    "path": full,
                    "size_kb": 0,
                    "type": "folder",
                    "mtime": os.path.getmtime(full)
                }
            except:
                continue

        # ---- FILES ----
        for file in files:
            full = os.path.join(root, file)
            try:
                new_index[file.lower()] = {
                    "filename": file,
                    "path": full,
                    "size_kb": round(os.path.getsize(full)/1024, 2),
                    "hash": sha256_file(full),
                    "type": "file",
                    "mtime": os.path.getmtime(full)
                }
            except:
                continue

    with INDEX_LOCK:
        INDEX.clear()
        INDEX.update(new_index)

# =========================

def refresh_loop():
    while True:
        build_index()
        time.sleep(REFRESH_INTERVAL)

def snapshot_loop():
    while True:
        try:
            with INDEX_LOCK:
                snap = dict(INDEX)
            with open(SNAPSHOT_FILE, "w") as f:
                json.dump(snap, f)
        except:
            pass
        time.sleep(SNAPSHOT_INTERVAL)

threading.Thread(target=refresh_loop, daemon=True).start()
threading.Thread(target=snapshot_loop, daemon=True).start()

build_index()

# =========================
# ROOT
# =========================

@app.get("/")
def root():
    return {"status": "running", "items": len(INDEX)}

# =========================
# ✅ SEARCH — FILES + FOLDERS
# =========================

@app.get("/search")
def search(q: str):
    q = q.lower()
    out = []

    with INDEX_LOCK:
        for name, v in INDEX.items():
            if q in name:

                if v["type"] == "folder":
                    dl = f"/download_folder?name={v['filename']}"
                else:
                    dl = f"/download?name={v['filename']}"

                out.append({
                    "filename": v["filename"],
                    "size_kb": v.get("size_kb", 0),
                    "type": v["type"],
                    "download_url": dl
                })

    return {"count": len(out), "results": out}

# =========================
# RECALL
# =========================

@app.get("/recall")
def recall(name: str):
    key = name.lower()
    with INDEX_LOCK:
        if key not in INDEX:
            raise HTTPException(404, "not found")
        return INDEX[key]

# =========================
# DOWNLOAD FILE
# =========================

@app.get("/download")
def download(name: str):
    key = name.lower()
    with INDEX_LOCK:
        if key not in INDEX:
            raise HTTPException(404, "not found")
        item = INDEX[key]

    if item["type"] != "file":
        raise HTTPException(400, "not a file")

    return FileResponse(item["path"], filename=item["filename"])

# =========================
# ✅ DOWNLOAD FOLDER AS ZIP
# =========================

@app.get("/download_folder")
def download_folder(name: str):

    key = name.lower()

    with INDEX_LOCK:
        if key not in INDEX:
            raise HTTPException(404, "not found")
        item = INDEX[key]

    if item["type"] != "folder":
        raise HTTPException(400, "not a folder")

    folder_path = item["path"]

    zip_path = shutil.make_archive(
        base_name=folder_path,
        format="zip",
        root_dir=folder_path
    )

    return FileResponse(zip_path, filename=os.path.basename(zip_path))

# =========================
# STORE LOCAL PATH
# =========================

@app.post("/store")
def store(source_path: str):

    if not os.path.exists(source_path):
        raise HTTPException(404, "source missing")

    h = sha256_file(source_path)

    with INDEX_LOCK:
        if any(v.get("hash") == h for v in INDEX.values() if v.get("type") == "file"):
            raise HTTPException(409, "duplicate")

    name = os.path.basename(source_path)
    target = unique_name(os.path.join(BASE_DIR, name))

    shutil.copy2(source_path, target)
    build_index()

    return {"stored": os.path.basename(target)}

# =========================
# REMOTE UPLOAD
# =========================

@app.post("/upload")
async def upload(file: UploadFile = File(...)):

    temp_path = unique_name(os.path.join(BASE_DIR, file.filename))

    with open(temp_path, "wb") as f:
        while chunk := await file.read(1024 * 1024):
            f.write(chunk)

    h = sha256_file(temp_path)

    with INDEX_LOCK:
        if any(v.get("hash") == h for v in INDEX.values() if v.get("type") == "file"):
            os.remove(temp_path)
            raise HTTPException(409, "duplicate")

    build_index()

    return {"uploaded": os.path.basename(temp_path)}

# =========================

@app.post("/refresh")
def refresh():
    build_index()
    return {"status": "refreshed"}

# =========================

@app.get("/stats")
def stats():
    return {"items": len(INDEX), "dir": BASE_DIR}
