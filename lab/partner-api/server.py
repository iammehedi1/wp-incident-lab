"""Synthetic third-party rates API for the slow-external-http scenario (lab only).

PARTNER_MODE=ok    answer every request after 80 ms with a small JSON body.
PARTNER_MODE=hang  accept the TCP connection, read the request, never answer
                   (a hung upstream: the client waits for its own timeout).
"""
import asyncio
import json
import os
import time

MODE = os.environ.get("PARTNER_MODE", "ok")
BODY = json.dumps({"currency": "EUR", "rates": {"USD": 1.08, "GBP": 0.85}, "source": "lab"}).encode()


async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        await reader.readuntil(b"\r\n\r\n")
    except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, ConnectionError):
        writer.close()
        return
    print(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} mode={MODE} request", flush=True)
    if MODE == "hang":
        await asyncio.sleep(3600)  # hold the socket open; the caller times out first
        return
    await asyncio.sleep(0.08)
    writer.write(
        b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\n"
        + f"Content-Length: {len(BODY)}\r\n\r\n".encode() + BODY
    )
    await writer.drain()
    writer.close()


async def main() -> None:
    server = await asyncio.start_server(handle, "0.0.0.0", 80, backlog=512)
    print(f"partner-api listening on :80 mode={MODE}", flush=True)
    async with server:
        await server.serve_forever()


asyncio.run(main())
