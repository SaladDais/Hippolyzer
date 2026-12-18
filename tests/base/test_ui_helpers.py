import asyncio
import contextvars
import socket

import pytest
from PySide6.QtCore import QCoreApplication

from hippolyzer.lib.base.ui_helpers import GUIEventLoop


@pytest.fixture
def gui_loop():
    app = QCoreApplication.instance() or QCoreApplication([])
    errors = []
    with GUIEventLoop(app) as loop:
        loop.set_exception_handler(lambda loop, context: errors.append(context))
        yield loop
    assert not errors, errors


@pytest.mark.parametrize("operation", ["reader", "writer"])
@pytest.mark.parametrize("context_mode", ["implicit", "explicit", "empty"])
def test_socket_callback_context(gui_loop, operation, context_mode):
    value = contextvars.ContextVar("value", default="default")
    context = contextvars.Context()
    if context_mode == "explicit":
        context.run(value.set, "registered")
    register = getattr(gui_loop, f"_add_{operation}")
    remove = getattr(gui_loop, f"remove_{operation}")

    async def exercise():
        left, right = socket.socketpair()
        with left, right:
            left.setblocking(False)
            right.setblocking(False)
            ready = gui_loop.create_future()

            def callback(argument):
                remove(left.fileno())
                ready.set_result((value.get(), argument))
                value.set("changed")

            kwargs = {} if context_mode == "implicit" else {"context": context}
            register(left.fileno(), callback, "argument", **kwargs)
            try:
                if operation == "reader":
                    right.send(b"x")
                result = await asyncio.wait_for(ready, 1)
            finally:
                remove(left.fileno())
            expected = "registered" if context_mode == "explicit" else "default"
            assert result == (expected, "argument")
            assert value.get() == "default"
            if context_mode != "implicit":
                assert context.get(value) == "changed"

    gui_loop.run_until_complete(exercise())


def test_stream_transport_socket_traffic(gui_loop):
    async def exercise():
        left, right = socket.socketpair()
        with left, right:
            left.setblocking(False)
            right.setblocking(False)
            reader = asyncio.StreamReader()
            protocol = asyncio.StreamReaderProtocol(reader)
            transport, _ = await gui_loop.create_connection(lambda: protocol, sock=left)
            try:
                await gui_loop.sock_sendall(right, b"request")
                assert await asyncio.wait_for(reader.readexactly(7), 1) == b"request"
                transport.write(b"reply")
                assert await asyncio.wait_for(gui_loop.sock_recv(right, 5), 1) == b"reply"
            finally:
                transport.close()
                await asyncio.sleep(0)

    gui_loop.run_until_complete(exercise())
