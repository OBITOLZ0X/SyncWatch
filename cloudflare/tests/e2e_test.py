"""End-to-end protocol test for the SyncWatch Cloudflare Worker.

Usage:
    python e2e_test.py wss://<your-worker>.<your-subdomain>.workers.dev
"""
import asyncio
import json
import sys
import uuid

import websockets

if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
    print("Usage: python e2e_test.py wss://<your-worker>.<your-subdomain>.workers.dev")
    sys.exit(0 if len(sys.argv) >= 2 else 2)

URL = sys.argv[1]


def enc(t, **kw):
    return json.dumps({"type": t, **kw})


async def recv(ws, timeout=6):
    return json.loads(await asyncio.wait_for(ws.recv(), timeout))


async def recv_until(ws, types, timeout=6):
    seen = []
    while True:
        m = await recv(ws, timeout)
        seen.append(m)
        if m["type"] in types:
            return m, seen


async def drain(ws, wait=0.4):
    out = []
    try:
        while True:
            out.append(json.loads(await asyncio.wait_for(ws.recv(), wait)))
    except (asyncio.TimeoutError, websockets.ConnectionClosed):
        pass
    return out


async def main():
    room = "e2e-" + uuid.uuid4().hex[:8]
    print("Target:", URL, "| room:", room)

    # 1. join without room name
    async with websockets.connect(URL) as ws:
        await ws.send(enc("join", username="x", room="", is_host=True))
        m = await recv(ws)
        assert m["type"] == "error" and "Room name" in m["message"], m

    # 2. room count request
    async with websockets.connect(URL) as ws:
        await ws.send(enc("room_count_request"))
        m = await recv(ws)
        assert m["type"] == "room_count_response", m
        print("room_count:", m["room_count"], m.get("rooms"))
        base_rooms = m["room_count"]

    # 3. join non-existent room
    async with websockets.connect(URL) as ws:
        await ws.send(enc("join", username="bob", room=room, is_host=False))
        m = await recv(ws)
        assert m["type"] == "error" and "not found" in m["message"], m

    # 4. host creates room
    host = await websockets.connect(URL)
    await host.send(enc("join", username="alice", room=room, password="pw",
                        is_host=True, max_users=3, share_info=True,
                        features_enabled=True, room_token="tok123"))
    welcome, _ = await recv_until(host, {"welcome"})
    assert welcome["host"] == "alice" and welcome["room"] == room, welcome
    assert welcome["host_file_name"] == "" and welcome["paused"] is True, welcome
    alice = welcome["users"]["alice"]
    assert alice["is_host"] is True and alice["permissions"]["kick"] is True
    print("OK host welcome")

    # 5. second host claim is rejected; wrong password rejected; unknown message ok
    async with websockets.connect(URL) as ws:
        await ws.send(enc("join", username="alice2", room=room, is_host=True))
        m = await recv(ws)
        assert m["type"] == "error" and "already exists" in m["message"], m

    async with websockets.connect(URL) as ws:
        await ws.send(enc("join", username="bob", room=room, password="bad", is_host=False))
        m = await recv(ws)
        assert m["type"] == "error" and "password" in m["message"], m

    # bob joins on his own connection
    bob = await websockets.connect(URL)
    await bob.send(enc("join", username="bob", room=room, password="pw", is_host=False))
    m = await recv(bob)
    assert m["type"] == "welcome" and m["host"] == "alice", m
    if True:
        seen_types = []
        for _ in range(20):
            try:
                m = json.loads(await asyncio.wait_for(host.recv(), 0.5))
                seen_types.append(m["type"])
                if m["type"] == "chat_broadcast":
                    break
            except asyncio.TimeoutError:
                break
        print("host saw on bob join:", seen_types)
        assert "user_joined" in seen_types and "user_update" in seen_types and "sync" in seen_types

        # duplicate username rejected
        async with websockets.connect(URL) as ws3:
            await ws3.send(enc("join", username="bob", room=room, password="pw", is_host=False))
            m = await recv(ws3)
            assert m["type"] == "error" and "taken" in m["message"], m
        print("OK join validation")

        # 6. file info + ready flow
        await host.send(enc("file_info", file_name="movie.mp4", file_size=1234, file_duration=60.0))
        m, seen = await recv_until(host, {"sync"})
        assert any(x["type"] == "user_update" for x in seen), seen
        m = json.loads(await asyncio.wait_for(host.recv(), 2))
        # system chat about load may still be pending; drain
        await drain(host, 0.3)
        await drain(bob, 0.3)

        await bob.send(enc("file_info", file_name="movie.mp4", file_size=1234, file_duration=60.0))
        await drain(host, 0.3)
        await drain(bob, 0.3)

        await host.send(enc("ready", is_ready=True))
        m, seen = await recv_until(host, {"user_update"})
        assert m["user"]["is_ready"] is True
        await drain(bob, 0.3)

        await bob.send(enc("ready", is_ready=True))
        m, seen = await recv_until(bob, {"all_ready"})
        m2, seen2 = await recv_until(host, {"all_ready"})
        print("OK ready -> all_ready")

        # bob (non-host) tries to start playback before anyone: both ready so allowed?
        # 7. host play/seek -> everyone gets sync (except sender)
        await host.send(enc("state_update", position=50.0, paused=False))
        m, seen = await recv_until(bob, {"sync"})
        assert m["paused"] is False and abs(m["position"] - 50.0) < 1.0 and m["set_by"] == "alice", m
        await drain(host, 0.3)
        await drain(bob, 0.3)
        print("OK host play -> sync broadcast")

        # 8. heartbeat from host keeps advancing position; bob heartbeat drift correction
        await asyncio.sleep(0.3)
        await host.send(enc("state_update", position=52.0, paused=False, heartbeat=True))
        await bob.send(enc("state_update", position=999.0, paused=False, heartbeat=True))
        m, seen = await recv_until(bob, {"sync"})
        assert m["set_by"] == "System" and m["paused"] is False and m["position"] < 60, m
        print("OK drift correction ->", round(m["position"], 2))

        # 9. chat + mute user + mute chat
        await bob.send(enc("chat", message="hello from bob"))
        m, _ = await recv_until(host, {"chat_broadcast"})
        assert m["message"] == "hello from bob" and m["username"] == "bob", m
        await host.send(enc("mute_user", target="bob", muted=True))
        m, _ = await recv_until(bob, {"permission_update"})
        assert m["value"] is False and m["permissions"]["chat"] is False, m
        await drain(host, 0.2)
        await drain(bob, 0.2)
        await bob.send(enc("chat", message="should be blocked"))
        extra = await drain(host, 0.4)
        assert not any(x.get("message") == "should be blocked" for x in extra), extra
        await host.send(enc("mute_user", target="bob", muted=False))
        await drain(host, 0.2)
        await drain(bob, 0.2)
        await host.send(enc("mute_chat", muted=True))
        m, _ = await recv_until(bob, {"chat_muted"})
        assert m["muted"] is True
        await drain(host, 0.2)
        await drain(bob, 0.2)
        await host.send(enc("mute_chat", muted=False))
        await drain(host, 0.2)
        await drain(bob, 0.2)
        print("OK chat & mute controls")

        # 10. non-host kick is ignored
        await bob.send(enc("kick", target="alice", reason="nope"))
        await asyncio.sleep(0.3)
        assert host.state.name == "OPEN"
        await drain(host, 0.2)

        # 11. host kicks bob
        await host.send(enc("kick", target="bob", reason="bye"))
        m, seen = await recv_until(bob, {"kicked"}, timeout=4)
        assert m["reason"] == "bye", m
        try:
            await asyncio.wait_for(bob.recv(), 3)
            raise AssertionError("bob socket should have been closed")
        except websockets.ConnectionClosed:
            pass
        m, seen = await recv_until(host, {"chat_broadcast"})  # bob left message comes after user_left/sync
        types = [x["type"] for x in seen]
        print("host saw after kick:", types)
        assert "user_left" in types
        await drain(host, 0.4)
        print("OK kick")

    # 12. host transfer when host disconnects; room deleted when empty
    charlie = await websockets.connect(URL)
    await charlie.send(enc("join", username="charlie", room=room, password="pw", is_host=False))
    wc, _ = await recv_until(charlie, {"welcome"})
    assert wc["host"] == "alice"
    # drain join-time notifications
    await drain(host, 0.4)
    await drain(charlie, 0.4)

    await host.close()
    seen = []
    while True:
        m = await recv(charlie)
        seen.append(m)
        if m["type"] == "chat_broadcast" and "left the room" in m.get("message", ""):
            break
    types = [x["type"] for x in seen]
    print("charlie saw after host left:", types)
    upd = [x for x in seen if x["type"] == "user_update"][0]
    assert upd["username"] == "charlie" and upd["user"]["is_host"] is True, upd
    assert upd.get("room_token") == "tok123", upd
    assert "user_left" in types and "sync" in types
    print("OK host transfer")

    await charlie.close()
    await asyncio.sleep(0.5)

    async with websockets.connect(URL) as ws:
        await ws.send(enc("room_count_request"))
        m = await recv(ws)
        assert m["room_count"] == base_rooms, (m, base_rooms)
        print("OK room deleted; room_count back to", m["room_count"])

    print("ALL E2E TESTS PASSED")


if __name__ == "__main__":
    asyncio.run(main())
