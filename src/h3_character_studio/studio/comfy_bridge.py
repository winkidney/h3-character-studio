"""Studio ownership and a dispatch lease for the pinned native ComfyUI server."""
import asyncio
import hmac
import os
import signal


def install_bridge(server, identity, key):
    from aiohttp import web

    admission = asyncio.Lock()
    mode = "studio"

    def matches(value):
        return isinstance(value, str) and hmac.compare_digest(value, key)

    @web.middleware
    async def prompt_gate(request, handler):
        if request.method != "POST" or request.path not in ("/prompt", "/api/prompt"):
            return await handler(request)
        async with admission:
            authorized = matches(request.headers.get("X-H3-Studio-Key"))
            if mode == "shutdown" or (mode == "studio") != authorized:
                return web.json_response({"error": "Switch between Studio and native mode from the desktop app"}, status=409)
            return await handler(request)

    def busy():
        return any(server.prompt_queue.get_current_queue())

    async def get_identity(_):
        return web.json_response({"instance": identity, "mode": mode})

    async def set_mode(request):
        nonlocal mode
        data = await request.json()
        desired = data.get("mode")
        if not matches(data.get("key")) or desired not in ("studio", "native"):
            return web.json_response({"error": "Not an owned Studio request"}, status=403)
        async with admission:
            if desired != mode and busy():
                return web.json_response({"error": "Wait for the current native queue to drain"}, status=409)
            mode = desired
            return web.json_response({"mode": mode})

    async def shutdown(request):
        nonlocal mode
        data = await request.json()
        if not matches(data.get("key")):
            return web.json_response({"error": "Not an owned Studio request"}, status=403)
        async with admission:
            if busy():
                return web.json_response({"error": "Native queue is not idle"}, status=409)
            mode = "shutdown"
            asyncio.get_running_loop().call_later(.2, lambda: os.kill(os.getpid(), signal.SIGTERM))
            return web.json_response({"closing": True})

    server.app.middlewares.append(prompt_gate)
    server.routes.get("/h3-studio/identity")(get_identity)
    server.routes.post("/h3-studio/mode")(set_mode)
    server.routes.post("/h3-studio/shutdown")(shutdown)
