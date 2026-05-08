import json
import os
import sqlite3
from datetime import datetime

from flask import Flask, g, jsonify, render_template, request

APP_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(APP_DIR, "api_log.db")

app = Flask(__name__)


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    con = sqlite3.connect(DB_PATH)
    cur = con.cursor()
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS api_calls (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            method TEXT NOT NULL,
            url TEXT NOT NULL,
            path TEXT NOT NULL,
            remote_addr TEXT,
            user_agent TEXT,
            query_string TEXT,
            request_headers TEXT,
            request_body TEXT,
            response_status INTEGER,
            response_body TEXT,
            duration_ms REAL
        )
        """
    )
    con.commit()
    con.close()


@app.before_request
def start_timer():
    g.start_time = datetime.utcnow()
    try:
        g.request_body = request.get_data(as_text=True)
    except Exception:
        g.request_body = ""


SKIP_LOG_PATHS = {"/favicon.ico", "/", "/api/last", "/api/all"}


@app.after_request
def log_request(response):
    if request.path.startswith("/static") or request.path in SKIP_LOG_PATHS:
        return response

    start = getattr(g, "start_time", None)
    duration_ms = None
    if start is not None:
        duration_ms = (datetime.utcnow() - start).total_seconds() * 1000.0

    headers_text = json.dumps({k: v for k, v in request.headers.items()})

    response_body = ""
    if not response.direct_passthrough:
        try:
            response_body = response.get_data(as_text=True)
        except Exception:
            response_body = ""

    try:
        con = sqlite3.connect(DB_PATH)
        cur = con.cursor()
        cur.execute(
            """
            INSERT INTO api_calls (
                timestamp, method, url, path, remote_addr, user_agent,
                query_string, request_headers, request_body,
                response_status, response_body, duration_ms
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                datetime.utcnow().isoformat(timespec="seconds") + "Z",
                request.method,
                request.url,
                request.path,
                request.remote_addr,
                request.headers.get("User-Agent", ""),
                request.query_string.decode("utf-8", errors="replace"),
                headers_text,
                getattr(g, "request_body", ""),
                response.status_code,
                response_body,
                duration_ms,
            ),
        )
        con.commit()
        con.close()
    except Exception as exc:
        app.logger.warning("Failed to log request: %s", exc)

    return response


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/post", methods=["POST"])
def api_post():
    payload = request.get_json(silent=True)
    return jsonify({"ok": True, "received": payload is not None})


@app.route("/api/echo", methods=["POST"])
def api_echo():
    payload = request.get_json(silent=True)
    return jsonify({"ok": True, "echo": payload})


SUMMARY_COLUMNS = (
    "id, timestamp, method, path, response_status, duration_ms, remote_addr"
)


@app.route("/api/last", methods=["GET"])
def api_last():
    db = get_db()
    row = db.execute(
        "SELECT * FROM api_calls ORDER BY id DESC LIMIT 1"
    ).fetchone()
    if row is None:
        return jsonify({"ok": True, "last": None})
    return jsonify({"ok": True, "last": dict(row)})


@app.route("/api/all", methods=["GET"])
def api_all():
    db = get_db()
    rows = db.execute(
        "SELECT " + SUMMARY_COLUMNS + " FROM api_calls ORDER BY id ASC"
    ).fetchall()
    return jsonify(
        {
            "ok": True,
            "count": len(rows),
            "logs": [dict(row) for row in rows],
        }
    )


if __name__ == "__main__":
    init_db()
    app.run(host="127.0.0.1", port=5000, debug=True)
