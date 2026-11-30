"""One JSON shape for every API response.

Success: {"ok": true,  "data": {...}}
Error:   {"ok": false, "error": {"code": "not_found", "message": "..."}}
"""

import logging

from flask import jsonify
from werkzeug.exceptions import HTTPException

log = logging.getLogger("blackbox.api")


def success(data, status=200):
    return jsonify({"ok": True, "data": data}), status


def error(code, message, status):
    return jsonify({"ok": False, "error": {"code": code, "message": message}}), status


def register_error_handlers(app):
    @app.errorhandler(HTTPException)
    def handle_http_error(exc):
        code = (exc.name or "error").lower().replace(" ", "_")
        return error(code, exc.description, exc.code)

    @app.errorhandler(Exception)
    def handle_unexpected(exc):
        # Log the details, but never send stack traces or paths to the client.
        log.exception("Unhandled error")
        return error("internal_error", "Something went wrong on the server.", 500)
