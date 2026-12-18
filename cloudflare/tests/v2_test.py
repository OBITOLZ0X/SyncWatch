"""Protocol v2 + legacy compatibility test for any SyncWatch server.

Usage:
    python v2_test.py ws://127.0.0.1:8765
    python v2_test.py wss://<your-worker>.<your-subdomain>.workers.dev
"""
import asyncio
import json
import sys
import time
import uuid

import websockets

if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
    print("Usage: python v2_test.py <ws:// or wss:// server URL>")
    sys.exit(0 if len(sys.argv) >= 2 else 2)

URL = sys.argv[1]


def enc(t, **kw):
    return json.dumps({"type": t, **kw})


class C:
    def __init__(self, ws):
        self.ws = ws
        self.raw_frames = []      # list of (t, parsed)
        self.items = []           # flattened messages
        self.batches_seen = 0

    @classmethod
    async def connect(cls):
        ws = await websockets.connect(URL)
        return cls(ws)

    async def send(self, t, **kw):
        await self.ws.send(enc(t, **kw))

    async def send_raw(self, raw):
        await self.ws.send(raw)

    def _ingest(self, raw):
        m = json.loads(raw)
        self.raw_frames.append(m)
        if m.get("type") == "batch":
            self.batches_seen += 1
            for sub in m.get("messages", []):
                self.items.append(sub)
        else:
            self.items.append(m)

    async def recv_raw(self, timeout=5):
        raw = await asyncio.wait_for(self.ws.recv(), timeout)
        self._ingest(raw)
        return self.raw_frames[-1]

    async def wait_type(self, types, timeout=5, skip_until=True):
        """Return (msg, seen_types). Consumes flattened items until a type matches."""
        if isinstance(types, str):
            types = {types}
        deadline = time.monotonic() + timeout
        seen = []
        while True:
            if self.items:
                m = self.items.pop(0)
                seen.append(m.get("type"))
                if m.get("type") in types:
                    return m, seen
                continue
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AssertionError(f"timeout waiting for {types}; seen={seen}; pending_items={self.items}")
            await self.recv_raw(timeout=remaining)

    async def drain(self, wait=0.25):
        out = []
        deadline = time.monotonic() + wait
        while True:
            while self.items:
                out.append(self.items.pop(0))
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            try:
                await self.recv_raw(timeout=remaining)
            except (asyncio.TimeoutError, websockets.ConnectionClosed):
                break
        return out

    async def close(self):
        await self.ws.close()


async def main():
    room = "t-" + uuid.uuid4().hex[:8]
    results = []

    def ok(name):
        results.append(name)
        print("OK", name)

    # ---- 1. room_count_request v2 fields ----
    c = await C.connect()
    ts = int(time.time() * 1000)
    await c.send("room_count_request", client_ts=ts)
    m, _ = await c.wait_type("room_count_response")
    assert m["proto"] == 2 and set(m["caps"]) == {"clock", "sched", "batch"}, m
    assert m["client_ts"] == ts and m["server_ts"] > ts - 5000, m
    await c.close()
    base_rooms = m["room_count"]
    ok("room_count v2 fields")

    # ---- 2. legacy host join (no v2 fields) ----
    legacy_host = await C.connect()
    await legacy_host.send("join", username="oldhost", room=room, password="pw",
                           is_host=True, max_users=3, share_info=True,
                           features_enabled=True, room_token="tok")
    w, _ = await legacy_host.wait_type("welcome")
    assert w["host"] == "oldhost" and w["paused"] is True, w
    assert w["proto"] == 2 and "sched" in w["caps"], w
    assert "client_ts" not in w, w
    assert "server_ts" in w and "seq" in w, w
    ok("legacy host welcome back-compat")

    # legacy heartbeat without client_ts should not crash / no pong needed
    await legacy_host.send("state_update", position=0.0, paused=True, heartbeat=True)
    await asyncio.sleep(0.1)
    await legacy_host.drain(0.15)

    # ---- 3. v2 host join with clock + caps ----
    room2 = "v2-" + uuid.uuid4().hex[:6]
    host = await C.connect()
    t0 = int(time.time() * 1000)
    await host.send("join", username="alice", room=room2, password="pw",
                    is_host=True, max_users=4, share_info=True,
                    features_enabled=True, room_token="tok2",
                    proto=2, caps=["clock", "sched", "batch"],
                    client_ts=t0, rtt_ms=100)
    w, _ = await host.wait_type("welcome")
    assert w["host"] == "alice" and w["room"] == room2
    assert w["client_ts"] == t0 and w["server_ts"] > 0 and w["proto"] == 2
    assert set(w["caps"]) == {"clock", "sched", "batch"}
    assert w["seq"] >= 1 and w["play_at"] == 0 and w["paused"] is True
    ok("v2 welcome clock echo + fields")

    # second v2 client joins
    bob = await C.connect()
    tb = int(time.time() * 1000)
    await bob.send("join", username="bob", room=room2, password="pw",
                   is_host=False, proto=2, caps=["clock", "sched", "batch"],
                   client_ts=tb, rtt_ms=20)
    wb, _ = await bob.wait_type("welcome")
    assert wb["client_ts"] == tb and wb["host"] == "alice" and len(wb["users"]) == 2
    # host should get join notifications (possibly batched)
    seen = await host.drain(0.35)
    seen_types = [x["type"] for x in seen]
    assert "user_joined" in seen_types and "sync" in seen_types and "user_update" in seen_types, seen_types
    await bob.drain(0.35)
    ok("v2 join notifications (coalesced/batched delivery)")

    # ---- 4. heartbeat piggyback pong ----
    tsp = int(time.time() * 1000)
    await host.send("state_update", position=0.0, paused=True, heartbeat=True,
                    client_ts=tsp, rtt_ms=100)
    m, _ = await host.wait_type("pong")
    assert m["client_ts"] == tsp and m["server_ts"] >= tsp - 1000, m
    assert m["rtt_ms"] == 100, m
    ok("heartbeat -> pong clock echo")

    # ---- 5. batch incoming envelope ----
    await host.send_raw(json.dumps({"type": "batch", "messages": [
        {"type": "chat", "message": "batched-chat-1"},
        {"type": "chat", "message": "batched-chat-2"},
    ]}))
    got_batch = []
    deadline = time.monotonic() + 3
    while len(got_batch) < 2 and time.monotonic() < deadline:
        m, _ = await bob.wait_type("chat_broadcast", timeout=1)
        if str(m.get("message", "")).startswith("batched-chat-"):
            got_batch.append(m["message"])
    assert got_batch == ["batched-chat-1", "batched-chat-2"], got_batch
    ok("incoming batch processed in order")

    await host.drain(0.2)
    await bob.drain(0.2)

    # ---- 6. file_info + ready -> ALL_READY ordering after scheduled SYNC ----
    await host.send("file_info", file_name="movie.mp4", file_size=1234, file_duration=120.0)
    await bob.send("file_info", file_name="movie.mp4", file_size=1234, file_duration=120.0)
    await host.drain(0.3)
    await bob.drain(0.3)

    await host.send("ready", is_ready=True)
    await host.drain(0.3)
    await bob.drain(0.3)

    await bob.send("ready", is_ready=True)
    bseen = []
    all_ready_idx = None
    sync_before = None
    for _ in range(8):
        try:
            m, _ = await bob.wait_type({"sync", "all_ready"}, timeout=1.5)
        except AssertionError:
            break
        bseen.append(m["type"])
        if m["type"] == "sync":
            if m.get("paused") is False:
                sync_before = m
        if m["type"] == "all_ready":
            all_ready_idx = len(bseen) - 1
            break
    assert all_ready_idx is not None, bseen
    assert sync_before is not None, bseen
    assert bseen.index("sync") < all_ready_idx, bseen
    assert sync_before["paused"] is False and sync_before["set_by"] == "System", sync_before
    lead = sync_before["play_at"] - sync_before["server_ts"]
    # rtt max 100 -> lead = 90 + 80 = 170 ms
    assert 120 <= lead <= 650 and abs(lead - 170) <= 5, (lead, sync_before)
    assert sync_before["seq"] >= 2
    ok(f"all_ready ordering + scheduled play_at lead={lead}ms seq={sync_before['seq']}")

    await host.drain(0.4)

    # ---- 7. host play/seek -> SYNC broadcast with v2 fields ----
    await asyncio.sleep(0.35)
    await host.send("state_update", position=50.0, paused=False)
    m, _ = await bob.wait_type("sync")
    assert m["paused"] is False and abs(m["position"] - 50.0) < 0.8
    assert m["set_by"] == "alice" and m["seq"] > sync_before["seq"]
    assert m["play_at"] > m["server_ts"] and 120 <= m["play_at"] - m["server_ts"] <= 650
    play_sync = m
    mh, _ = await host.wait_type("sync")
    assert mh["seq"] == m["seq"] and mh["play_at"] == m["play_at"], (mh, m)
    ok("host play/seek -> v2 sync (echo to v2 actor)")

    await host.drain(0.4)
    await bob.drain(0.4)

    # ---- 8. non-host heartbeat timestamp-only must not overwrite timeline ----
    await asyncio.sleep(0.4)
    t_before = int(time.time() * 1000)
    expected_pos = play_sync["position"] + (time.time() * 1000 - play_sync["server_ts"]) / 1000.0
    await bob.send("state_update", position=expected_pos, paused=False, heartbeat=True,
                   client_ts=int(time.time() * 1000), rtt_ms=20)
    # Bob receives pong only (no drift since 52 is close)
    got = await bob.drain(0.35)
    types = [x["type"] for x in got]
    assert "pong" in types, types
    assert not any(x["type"] == "sync" for x in got), types
    # host heartbeat reflects its own timeline; bob's heartbeat didn't corrupt room
    await host.send("state_update", position=52.0, paused=False, heartbeat=True,
                    client_ts=int(time.time() * 1000), rtt_ms=100)
    got_h = await host.drain(0.3)
    assert not any(x["type"] == "sync" for x in got_h), got_h
    ok("non-host heartbeat does not overwrite timeline")

    # ---- 9. drift correction cooldown ----
    await asyncio.sleep(0.15)
    await bob.send("state_update", position=999.0, paused=False, heartbeat=True,
                   client_ts=int(time.time() * 1000), rtt_ms=20)
    m, _ = await bob.wait_type("sync")
    assert m["set_by"] == "System" and m["paused"] is False and 50 < m["position"] < 60, m
    first_seq = m["seq"]
    # immediate second drift heartbeat should be suppressed by cooldown
    await bob.send("state_update", position=999.0, paused=False, heartbeat=True,
                   client_ts=int(time.time() * 1000), rtt_ms=20)
    got = await bob.drain(0.35)
    assert not any(x["type"] == "sync" for x in got), [x["type"] for x in got]
    ok("drift correction + cooldown")

    # ---- 10. non-host timestamp-only state_update ignored ----
    await host.drain(0.2)
    expected_pos = play_sync["position"] + (time.time() * 1000 - play_sync["server_ts"]) / 1000.0
    await bob.send("state_update", position=expected_pos, paused=False)
    got_h = await host.drain(0.25)
    assert not any(x["type"] == "sync" for x in got_h), [x["type"] for x in got_h]
    # non-host actual pause should flip room to paused
    await bob.send("state_update", position=expected_pos, paused=True)
    m, _ = await host.wait_type("sync")
    assert m["paused"] is True and m["play_at"] == 0 and m["set_by"] == "bob", m
    ok("non-host ignore timestamp-only, pause works")

    await host.drain(0.4)
    await bob.drain(0.4)

    # ---- 11. host heartbeat resume -> scheduled sync ----
    await host.send("make_ready", target="bob")
    await host.drain(0.35)
    await bob.drain(0.35)
    await host.send("ready", is_ready=True)
    await host.drain(0.3)
    await bob.drain(0.3)
    # Ensure all ready without auto play? bob was made ready, host ready -> auto play triggered
    await host.send("state_update", position=10.0, paused=True)
    await host.drain(0.35)
    await bob.drain(0.35)
    # host heartbeat paused -> playing
    await host.send("state_update", position=12.0, paused=False, heartbeat=True,
                    client_ts=int(time.time() * 1000), rtt_ms=100)
    m, _ = await bob.wait_type("sync")
    assert m["paused"] is False and m["play_at"] > m["server_ts"], m
    mh2, _ = await host.wait_type("sync")
    assert mh2["paused"] is False and mh2["play_at"] == m["play_at"], mh2
    ok("host heartbeat resume emits scheduled sync (v2 actor echoed)")

    await host.drain(0.4)
    await bob.drain(0.4)

    # ---- 12. outgoing server batching for v2 clients ----
    # trigger burst: host sends unready_all -> USER_UPDATE + SYNC + CHAT; with batch
    # should be delivered in <= small number of frames and at least one batch envelope.
    host.batches_seen = 0
    bob.batches_seen = 0
    await host.send("unready_all")
    await host.drain(0.4)
    await bob.drain(0.4)
    assert bob.batches_seen > 0 or host.batches_seen > 0, (bob.batches_seen, host.batches_seen)
    ok(f"outgoing batching active (bob={bob.batches_seen}, host={host.batches_seen})")

    # ---- 13. legacy client gets raw frames (no batch envelope), can chat ----
    legacy2 = await C.connect()
    a = int(time.time() * 1000)
    await legacy2.send("join", username="legacy", room=room2, password="pw", is_host=False)
    wl, _ = await legacy2.wait_type("welcome")
    assert wl["host"] == "alice"
    seen_types = set()
    for _ in range(10):
        m, _ = await legacy2.wait_type({"user_joined", "user_update", "sync", "chat_broadcast"}, timeout=1)
        seen_types.add(m["type"])
        if m["type"] == "chat_broadcast":
            break
    assert legacy2.batches_seen == 0, legacy2.raw_frames
    assert legacy2.raw_frames and all(f.get("type") != "batch" for f in legacy2.raw_frames)
    ok("legacy client receives raw frames only")

    # kick legacy client
    await host.send("kick", target="legacy", reason="bye")
    m, _ = await legacy2.wait_type("kicked")
    assert m["reason"] == "bye", m
    try:
        await asyncio.wait_for(legacy2.ws.recv(), 2)
        raise AssertionError("should close")
    except websockets.ConnectionClosed:
        pass
    ok("kick legacy client delivered + closed")

    # kick v2 batched client
    await host.send("kick", target="bob", reason="bye2")
    m, _ = await bob.wait_type("kicked")
    assert m["reason"] == "bye2", m
    try:
        await asyncio.wait_for(bob.ws.recv(), 2.5)
        raise AssertionError("should close")
    except websockets.ConnectionClosed:
        pass
    ok("kick v2 client delivered + closed")

    # host transfer to v2? create third and test host disconnect -> user_update + room_token
    carol = await C.connect()
    await carol.send("join", username="carol", room=room2, password="pw", is_host=False,
                     proto=2, caps=["clock", "sched", "batch"], client_ts=int(time.time()*1000))
    await carol.wait_type("welcome")
    await host.drain(0.3)
    await carol.drain(0.3)
    await host.close()
    seen = []
    upd = None
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        try:
            m, _ = await carol.wait_type({"user_update", "user_left", "sync", "chat_broadcast"}, timeout=1)
        except AssertionError:
            break
        seen.append(m)
        if m["type"] == "user_update" and m.get("username") == "carol":
            upd = m
        if m["type"] == "chat_broadcast" and "left the room" in m.get("message", ""):
            break
    types = [x["type"] for x in seen]
    assert upd is not None and upd["user"]["is_host"] is True, seen
    assert upd.get("room_token") == "tok2", upd
    assert "user_left" in types and "sync" in types, types
    ok("host transfer + room_token")

    await carol.close()
    await legacy_host.close()
    await asyncio.sleep(0.3)
    c = await C.connect()
    await c.send("room_count_request")
    m, _ = await c.wait_type("room_count_response")
    assert m["room_count"] == base_rooms, (m, base_rooms)
    await c.close()
    ok("empty rooms deleted")

    print("ALL PYTHON SERVER V2 TESTS PASSED:", len(results))


if __name__ == "__main__":
    asyncio.run(main())
