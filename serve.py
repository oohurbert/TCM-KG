#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
中医智能查询系统 · 本地服务（P1）
=====================================================================
只用 Python 标准库 + kuzu，不装 Flask/FastAPI，不起系统服务。
双击 start.bat 即可：自动选端口、自动开浏览器、Ctrl+C 或关窗即停。

接口：
    GET /api/bootstrap            词典（症状/修饰/病位）+ 统计
    GET /api/ask?q=咳嗽 黄痰 发热   以症测方 + 首屏子图
    GET /api/neighbors?uid=F:小青龙汤   展开一跳邻居
    GET /api/detail?uid=S:咳嗽      节点详情（属性 + 分组关联）
    GET /api/stats                库内家底
=====================================================================
"""

import csv
import json
import mimetypes
import os
import socket
import sys
import threading
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"

try:
    import admin
    import api
    import tcm
except ImportError as e:
    sys.exit(f"依赖缺失：{e}\n请先执行 pip install kuzu -i https://mirrors.aliyun.com/pypi/simple/")


def parse_terms(raw):
    if not raw:
        return []
    for ch in ("，", "、", ",", "；", ";", "\n", "\t"):
        raw = raw.replace(ch, " ")
    return [t for t in raw.split(" ") if t.strip()]


class Handler(BaseHTTPRequestHandler):
    server_version = "TCMGraph/1.0"

    def log_message(self, fmt, *args):
        pass  # 静音访问日志，控制台只留关键信息

    # ---------------- 响应工具
    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    # ---------------- 写接口（数据管理）：改动只落 CSV，随后重建库
    def do_POST(self):
        u = urlparse(self.path)
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
        except Exception:
            return self._json({"error": "请求体不是 JSON"}, 400)
        try:
            return self._post(u.path, body)
        except Exception:
            traceback.print_exc()
            return self._json({"error": traceback.format_exc(limit=2)}, 500)

    def _post(self, path, body):
        if path == "/api/admin/save":
            table, row = body.get("table"), body.get("row") or {}
            r = admin.save(table, row)
            if r.get("ok"):
                with api.LOCK:
                    # 边表改动走全量重建：删掉的边不会自己消失（旧边残留是反复踩的坑）
                    r["rebuild"] = admin.rebuild(api.conn(), full=bool(r.get("full")),
                                                 only=None if r.get("full") else [table])
                    lb = r.get("label")
                    if lb and r.get("key"):
                        c = api.conn()
                        deg = tcm.q(c, f"MATCH (n:{lb} {{uid:$u}})-[x]-() RETURN count(x)",
                                    {"u": r["key"]})[0][0]
                        if deg == 0:
                            r["warn"] = "这个节点还没连任何关系，图上会悬空"
            return self._json(r, 200 if r.get("ok") else 400)

        if path == "/api/admin/delete":
            r = admin.delete(body.get("table"), body.get("key") or "", int(body.get("force") or 0))
            if r.get("ok"):
                with api.LOCK:
                    r["rebuild"] = admin.rebuild(api.conn(), full=True)
            return self._json(r, 200 if r.get("ok") else 400)

        if path == "/api/admin/undo":
            r = admin.undo()
            if r.get("ok"):
                with api.LOCK:
                    r["rebuild"] = admin.rebuild(api.conn(), full=bool(r.get("full")),
                                                 only=None if r.get("full") else [r["table"]])
            return self._json(r, 200 if r.get("ok") else 400)

        if path == "/api/admin/reload":
            with api.LOCK:
                r = admin.rebuild(api.conn(), full=bool(body.get("full")))
            return self._json(r)

        return self._json({"error": f"未知接口 {path}"}, 404)

    def _file(self, path: Path):
        if not path.exists() or not path.is_file():
            self.send_error(404, "Not Found")
            return
        ctype = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        if path.suffix == ".js":
            ctype = "application/javascript; charset=utf-8"
        elif path.suffix == ".css":
            ctype = "text/css; charset=utf-8"
        elif path.suffix == ".html":
            ctype = "text/html; charset=utf-8"
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    # ---------------- 路由
    def do_GET(self):
        u = urlparse(self.path)
        qs = parse_qs(u.query)
        one = lambda k, d="": (qs.get(k, [d])[0])

        try:
            if u.path.startswith("/api/"):
                return self._api(u.path, one)

            rel = "index.html" if u.path in ("/", "") else u.path.lstrip("/")
            target = (WEB / rel).resolve()
            if WEB.resolve() not in target.parents and target != WEB.resolve():
                return self.send_error(403, "Forbidden")
            return self._file(target)
        except Exception:
            traceback.print_exc()
            return self._json({"error": traceback.format_exc(limit=2)}, 500)

    def _api(self, path, one):
        if path == "/api/bootstrap":
            return self._json(api.dict_data())

        if path == "/api/version":
            c = api.conn()
            with api.LOCK:
                herb = tcm.q(c, "MATCH (h:Herb) WHERE h.uid <> 'META' RETURN count(*)")[0][0]
                bencao = tcm.q(c, "MATCH (h:Herb) WHERE h.bc_text IS NOT NULL RETURN count(*)")[0][0]
            return self._json({"build": tcm.BUILD, "herb": herb, "bencao": bencao})

        if path == "/api/stats":
            return self._json(api.stats_data())

        if path == "/api/ask":
            terms = parse_terms(one("q"))
            if not terms:
                return self._json({"error": "没有输入症状"}, 400)
            mw = float(one("mw", "0.5") or 0.5)
            c = api.conn()
            with api.LOCK:
                data = tcm.ask_data(c, terms, mw)
                try:
                    data["tb_hits"] = api.tb_hits(c, terms)
                except Exception:
                    data["tb_hits"] = []
                try:
                    data["by_name"] = api.formula_by_name(c, terms)
                except Exception:
                    data["by_name"] = []
                if data["symptoms"] or data["qualifiers"] or data.get("pulses") or data.get("tongues"):
                    data["graph"] = api.seed_graph(data)
            return self._json(data)

        if path == "/api/find":
            return self._json(api.find(one("q")))
        if path == "/api/neighbors":
            uid = one("uid")
            if not uid:
                return self._json({"error": "缺 uid"}, 400)
            return self._json(api.neighbors(uid))

        if path == "/api/detail":
            uid = one("uid")
            if not uid:
                return self._json({"error": "缺 uid"}, 400)
            return self._json(api.detail(uid))

        # ---------------- 数据管理（P5）
        if path == "/api/admin/tables":
            return self._json(admin.tables())

        if path == "/api/admin/rows":
            return self._json(admin.rows(one("t"), one("q"),
                                         int(one("limit", "80") or 80), int(one("offset", "0") or 0)))

        if path == "/api/admin/rels":
            return self._json(admin.rels_for(one("uid")))

        if path == "/api/admin/opts":
            return self._json(admin.opts(one("label"), one("q")))

        if path == "/api/admin/log":
            p = admin.HIST / "changelog.csv"
            if not p.exists():
                return self._json({"rows": []})
            with open(p, "r", encoding="utf-8-sig", newline="") as f:
                rd = list(csv.reader(f))
            return self._json({"head": rd[0] if rd else [], "rows": rd[-60:][::-1]})

        return self._json({"error": f"未知接口 {path}"}, 404)


def pick_port(start=8848, tries=8):
    for p in range(start, start + tries):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("127.0.0.1", p))
                return p
            except OSError:
                continue
    raise SystemExit(f"{start}-{start + tries - 1} 端口都被占用，请关掉占用程序再试")


def main():
    db = tcm.DEFAULT_DB
    if not Path(db).exists():
        sys.exit(f"找不到数据库：{db}\n请先执行：python tcm.py init  然后  python tcm.py import --dir data")

    try:
        st = api.stats_data()
    except Exception as e:
        sys.exit(f"数据库读不出来：{e}\n若库文件损坏，执行 python tcm.py init --force 重建后重新导入")

    if st["labels"].get("Symptom", 0) == 0:
        sys.exit("库里还没有数据。请先执行：python tcm.py import --dir data")

    port = pick_port()
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}/"

    print("=" * 58)
    print(f"  中医智能查询系统  已启动   [{tcm.BUILD}]")
    print(f"  地址：{url}")
    print(f"  库内：症状 {st['labels'].get('Symptom',0)} / 方 {st['labels'].get('Formula',0)}"
          f" / 药 {st['labels'].get('Herb',0)} / 证候 {st['labels'].get('Syndrome',0)}"
          f" / 病机原子 {st['labels'].get('Pathogenesis',0)}")
    print(f"  数据管理：左侧「数据管理」按钮可增改删，改动写回 data/*.csv 后自动重建库")
    print(f"  舌脉：脉象 {st['labels'].get('Pulse',0)} / 舌象 {st['labels'].get('Tongue',0)}"
          f" / 舌部位 {st['labels'].get('TongueArea',0)}")
    bq = tcm.q(api.conn(), "MATCH (h:Herb) WHERE h.bc_text IS NOT NULL RETURN count(*)")[0][0]
    print(f"  本草层：{bq} 条本经原文" + ("" if bq else "   ← 0 条说明还没跑 import，见 README"))
    print("  关闭：按 Ctrl+C，或直接关掉这个窗口")
    print("=" * 58)
    threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")
    finally:
        srv.server_close()


if __name__ == "__main__":
    os.chdir(ROOT)
    main()
