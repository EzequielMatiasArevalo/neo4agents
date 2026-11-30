"""Tool errors carry an HTTP status and a message written for the calling model: say what was wrong
and what to do instead."""

from __future__ import annotations


class ToolError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def bad_request(message: str) -> ToolError:
    return ToolError(400, message)


def forbidden(message: str) -> ToolError:
    return ToolError(403, message)


def not_found(message: str) -> ToolError:
    return ToolError(404, message)


def conflict(message: str) -> ToolError:
    return ToolError(409, message)


def invalid(message: str) -> ToolError:
    return ToolError(422, message)


def quota(message: str) -> ToolError:
    return ToolError(429, message)


def disabled(message: str) -> ToolError:
    return ToolError(503, message)
